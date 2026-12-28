"""The execution lab: which way of working a large order costs least?

For every seed and regime the lab runs the same market several times: once with an executor that
does nothing (the reference, i.e. what the market would have done without us) and once per
strategy. Because the simulation is deterministic, the market is identical up to the moment the
executor starts, so the difference from the reference *is* our market impact.

Metrics per run (buy side shown; signs flip for a sell):

* implementation shortfall (bps) = (average fill price - arrival mid) / arrival mid, plus the
  opportunity cost of anything left unfilled, valued at the mid at the deadline;
* market impact (bps) = our mid minus the reference mid, at the deadline and 30 s later;
* completion, participation (our share of market volume) and time to finish.

Across seeds the lab reports mean cost and its spread (timing risk). Almgren-Chriss frames exactly
this trade-off: trade fast and pay impact, or trade slowly and carry price risk.
"""

from __future__ import annotations

import itertools
import json
import math
import random
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.engine.events import EventType
from app.engine.session import BotSpec, Session, SessionConfig
from app.surveillance.adaptive import LAB_DIR

POPULATION = (
    ("liquidity", 2),
    ("noise", 4),
    ("momentum", 1),
    ("meanrev", 1),
    ("book_reader", 1),
    ("value", 3),
)
EXEC_PID = "executor-1"

DEFAULT_STRATEGIES: list[dict] = [
    {"id": "immediate", "label": "Immediate (all at once)", "strategy": "immediate"},
    {"id": "twap", "label": "TWAP", "strategy": "twap"},
    {"id": "vwap", "label": "VWAP (reference volume profile)", "strategy": "vwap"},
    {"id": "pov", "label": "POV 30% of volume", "strategy": "pov", "participation": 0.3},
    {"id": "ac2", "label": "Almgren-Chriss, urgency κT = 2", "strategy": "ac", "urgency": 2.0},
    {"id": "ac6", "label": "Almgren-Chriss, urgency κT = 6", "strategy": "ac", "urgency": 6.0},
    {
        "id": "passive",
        "label": "Passive (rest at the bid, cross at the end)",
        "strategy": "passive",
    },
]


@dataclass
class ExecConfig:
    """The parent order and how many markets to test it in."""

    side: str = "BUY"
    total_qty: int = 1500
    start_s: int = 10
    horizon_s: int = 60
    tail_s: int = 30
    slice_s: int = 2
    seeds: int = 5
    regimes: list[str] = field(default_factory=lambda: ["normal", "volatile"])
    strategies: list[dict] = field(default_factory=lambda: [dict(s) for s in DEFAULT_STRATEGIES])
    seed: int = 21

    def validate(self) -> str | None:
        """Return a problem, or None."""
        if self.side not in ("BUY", "SELL"):
            return "side must be BUY or SELL"
        if not 100 <= self.total_qty <= 9000:
            return "total_qty must be 100-9000"
        if not 10 <= self.horizon_s <= 300:
            return "horizon_s must be 10-300"
        if not 1 <= self.seeds <= 30:
            return "seeds must be 1-30"
        if not self.regimes or any(r not in ("calm", "normal", "volatile") for r in self.regimes):
            return "regimes must be calm, normal or volatile"
        if not self.strategies:
            return "choose at least one strategy"
        return None

    @property
    def duration_s(self) -> int:
        return self.start_s + self.horizon_s + self.tail_s


def _session(cfg: ExecConfig, seed: int, regime: str, params: dict) -> Session:
    bots = [BotSpec(t, n) for t, n in POPULATION]
    exec_params = {
        "side": cfg.side,
        "total_qty": cfg.total_qty,
        "start_s": cfg.start_s,
        "horizon_s": cfg.horizon_s,
        "slice_s": cfg.slice_s,
        "position_limit": cfg.total_qty + 500,
        **params,
    }
    bots.append(BotSpec("executor", 1, exec_params))
    s = Session(
        SessionConfig(
            name="Execution lab", duration_s=cfg.duration_s, regime=regime, bots=bots, seed=seed
        )
    )
    s.run_to_end()
    return s


def _mid_at(session: Session, t_s: float) -> float | None:
    best = None
    for h in session.pnl_history:
        if h["t"] > t_s + 1e-9:
            break
        if h.get("mid") is not None:
            best = h["mid"]
    return best


def _volume_profile(ref: Session, cfg: ExecConfig) -> list[float]:
    """Market volume per slice during the horizon, from the reference run."""
    start, end = cfg.start_s * 1000, (cfg.start_s + cfg.horizon_s) * 1000
    n = math.ceil(cfg.horizon_s / cfg.slice_s)
    prof = [0.0] * n
    for e in ref.engine.log.since(0):
        if e.type is EventType.TRADE and start <= e.ts_ms < end:
            prof[min(n - 1, (e.ts_ms - start) // (cfg.slice_s * 1000))] += e.payload["qty"]
    return [p + 1.0 for p in prof]  # never zero


def _market_stats(ref: Session, cfg: ExecConfig) -> dict:
    """Volatility, spread and volume rate of the reference market (for Almgren-Chriss)."""
    mids = [h["mid"] for h in ref.pnl_history if h.get("mid")]
    rets = [b - a for a, b in itertools.pairwise(mids)]
    sigma = statistics.pstdev(rets) if len(rets) > 1 else 0.0  # price units per √s
    vol_rate = ref.engine.total_volume / max(1, cfg.duration_s)
    return {"sigma_per_s": sigma, "volume_per_s": vol_rate}


def _run_metrics(run: Session, ref: Session, cfg: ExecConfig) -> dict:
    side = 1 if cfg.side == "BUY" else -1
    arrival = _mid_at(ref, cfg.start_s) or 100.0
    end_t = cfg.start_s + cfg.horizon_s
    fills = []
    traded_by_market = 0
    for e in run.engine.log.since(0):
        if e.type is not EventType.TRADE:
            continue
        p = e.payload
        if cfg.start_s * 1000 <= e.ts_ms <= end_t * 1000 + 1000:
            traded_by_market += p["qty"]
        if EXEC_PID in (p["buyer_id"], p["seller_id"]):
            fills.append((e.ts_ms, p["qty"], p["price_ticks"] / 100))
    done = sum(q for _, q, _ in fills)
    cost = sum(side * (px - arrival) * q for _, q, px in fills)
    end_mid = _mid_at(run, end_t) or arrival
    unfilled = max(0, cfg.total_qty - done)
    cost += unfilled * side * (end_mid - arrival)
    shortfall_bps = cost / (cfg.total_qty * arrival) * 1e4
    ref_end, ref_after = _mid_at(ref, end_t), _mid_at(ref, end_t + cfg.tail_s - 1)
    run_after = _mid_at(run, end_t + cfg.tail_s - 1)
    impact_end = side * (end_mid - ref_end) / arrival * 1e4 if ref_end else None
    impact_after = (
        side * (run_after - ref_after) / arrival * 1e4 if ref_after and run_after else None
    )
    cum = []
    total = 0
    k = 0
    fills.sort()
    for sec in range(cfg.start_s, cfg.duration_s + 1):
        while k < len(fills) and fills[k][0] <= sec * 1000:
            total += fills[k][1]
            k += 1
        cum.append(round(total / cfg.total_qty, 4))
    finished = next(
        (
            s
            for s, c in zip(range(cfg.start_s, cfg.duration_s + 1), cum, strict=False)
            if c >= 0.999
        ),
        None,
    )
    return {
        "shortfall_bps": round(shortfall_bps, 3),
        "avg_price": round(sum(px * q for _, q, px in fills) / done, 4) if done else None,
        "arrival_mid": arrival,
        "completion": round(done / cfg.total_qty, 4),
        "participation": round(done / traded_by_market, 4) if traded_by_market else None,
        "impact_end_bps": None if impact_end is None else round(impact_end, 3),
        "impact_after_bps": None if impact_after is None else round(impact_after, 3),
        "time_to_finish_s": None if finished is None else finished - cfg.start_s,
        "schedule": cum,
    }


def _summary(values: list[float], rng: random.Random) -> dict:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"mean": None, "sd": None, "ci": None, "n": 0}
    out = {
        "mean": round(statistics.mean(vals), 3),
        "sd": round(statistics.pstdev(vals), 3) if len(vals) > 1 else 0.0,
        "n": len(vals),
        "ci": None,
    }
    if len(vals) > 1:
        means = sorted(statistics.mean(rng.choices(vals, k=len(vals))) for _ in range(300))
        out["ci"] = [round(means[7], 3), round(means[292], 3)]
    return out


def run_execution_lab(
    cfg: ExecConfig, progress: Callable[[float, str], None] | None = None
) -> dict:
    """Run the reference and every strategy on every seed and regime."""
    problem = cfg.validate()
    if problem:
        raise ValueError(problem)
    say = progress or (lambda _f, _m: None)
    started = time.time()
    rng = random.Random(cfg.seed)
    markets = [(cfg.seed * 1000 + i, r) for r in cfg.regimes for i in range(cfg.seeds)]
    total = len(markets) * (len(cfg.strategies) + 1)
    step = 0
    per: dict[str, list[dict]] = {s["id"]: [] for s in cfg.strategies}
    stats_rows = []
    for seed, regime in markets:
        ref = _session(cfg, seed, regime, {"strategy": "none"})
        step += 1
        stats_rows.append(_market_stats(ref, cfg))
        profile = _volume_profile(ref, cfg)
        for spec in cfg.strategies:
            params = {k: v for k, v in spec.items() if k not in ("id", "label")}
            if params["strategy"] == "vwap":
                params["profile"] = profile
            run = _session(cfg, seed, regime, params)
            m = _run_metrics(run, ref, cfg)
            m.update({"seed": seed, "regime": regime})
            per[spec["id"]].append(m)
            step += 1
            say(step / total, f"{regime} seed {seed - cfg.seed * 1000 + 1}: {spec['label']}")
    sigma = statistics.mean(r["sigma_per_s"] for r in stats_rows)
    vol_rate = statistics.mean(r["volume_per_s"] for r in stats_rows)
    strategies = []
    for spec in cfg.strategies:
        rows = per[spec["id"]]
        n = len(rows[0]["schedule"]) if rows else 0
        sched = [round(statistics.mean(r["schedule"][i] for r in rows), 4) for i in range(n)]
        by_regime = {
            reg: _summary([r["shortfall_bps"] for r in rows if r["regime"] == reg], rng)
            for reg in cfg.regimes
        }
        strategies.append(
            {
                **{k: v for k, v in spec.items()},
                "shortfall_bps": _summary([r["shortfall_bps"] for r in rows], rng),
                "shortfall_by_regime": by_regime,
                "impact_end_bps": _summary([r["impact_end_bps"] for r in rows], rng),
                "impact_after_bps": _summary([r["impact_after_bps"] for r in rows], rng),
                "completion": _summary([r["completion"] for r in rows], rng),
                "participation": _summary([r["participation"] for r in rows], rng),
                "time_to_finish_s": _summary([r["time_to_finish_s"] for r in rows], rng),
                "schedule": sched,
                "runs": [{k: v for k, v in r.items() if k != "schedule"} for r in rows],
            }
        )
    # Almgren-Chriss reading: with κ = urgency / T and a rough temporary-impact coefficient
    # η ≈ half a tick per share per second of trading rate relative to market volume, the implied
    # risk aversion is λ = κ² η / σ². Rough by construction; shown for intuition only.
    eta = 0.005 / max(1.0, vol_rate)
    implied = {}
    for spec in cfg.strategies:
        if spec.get("strategy") == "ac":
            kappa = float(spec.get("urgency", 2.0)) / cfg.horizon_s
            implied[spec["id"]] = kappa**2 * eta / sigma**2 if sigma > 0 else None
    return {
        "kind": "execution",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "config": asdict(cfg),
        "market": {
            "sigma_per_s": round(sigma, 5),
            "volume_per_s": round(vol_rate, 2),
            "eta_rough": eta,
            "implied_lambda": implied,
        },
        "strategies": strategies,
        "schedule_seconds": list(range(0, cfg.horizon_s + cfg.tail_s + 1)),
        "notes": [
            "Implementation shortfall is measured against the arrival mid (the mid when the "
            "order starts), including the cost of anything left unfilled at the deadline.",
            "Market impact compares our market with a reference run of the same seed in which "
            "the executor does nothing; the two are identical until the order starts.",
            "Every strategy faces the same seeds and regimes; spread across seeds is timing "
            "risk. Intervals are bootstrap 95% intervals of the mean.",
            "Almgren-Chriss: holdings x(t) = X·sinh(κ(T-t))/sinh(κT). κT = 0 is TWAP; bigger "
            "is more front-loaded (more impact, less price risk). The implied risk aversion λ "
            "uses a rough impact estimate and is shown for intuition, not as a calibrated value.",
        ],
    }


def save_execution(results: dict, lab_dir: Path = LAB_DIR) -> Path:
    """Write the results and mark them as the latest."""
    lab_dir.mkdir(parents=True, exist_ok=True)
    path = lab_dir / f"execution-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=1))
    (lab_dir / "execution_latest.json").write_text(json.dumps(results, indent=1))
    return path
