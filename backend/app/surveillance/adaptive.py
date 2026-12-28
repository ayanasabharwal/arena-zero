"""Adaptive surveillance.

Layers on top of the original rules (layer 1):

* **Statistical** (layer 2): each trader's cancel share, order lifetimes, distance from the touch,
  order size and message rate, compared with the rest of the market.
* **Temporal** (layer 3): "display → opposite fill → cancel" episodes. A trader shows size on one
  side, gets filled on the other side while it rests, then pulls it. Scored by how much of the
  visible depth the display was and how lopsided it was against the real fill, so splitting an
  order, moving it closer or holding it longer doesn't hide it.
* **Cross-agent** (layer 4): pairs of traders. Wash trading (two accounts mostly trading with each
  other) and collusion (one account's fake display lines up with another account's fills).
* **Behavioural model** (layer 5): a small logistic-regression model turns the features into one
  suspicion score. It is retrained between benchmark rounds on labelled runs, including attacks
  that slipped through, and its alert threshold is calibrated on honest traders only.

Every evaluation uses only events that have already happened (no look-ahead).
"""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

from app.engine.events import Event, EventType
from app.engine.matching import MatchingEngine
from app.engine.models import Side
from app.surveillance.engine import SurveillanceEngine, fmt_clock
from app.surveillance.rules import Rule, Severity

WINDOW_MS = 20_000
PAIR_WINDOW_MS = 60_000  # cross-agent patterns need a longer view to separate from chance
MIN_TRADERS = 6  # below this, comparing a trader with "the market" means little
EVAL_EVERY_MS = 2_000
DEPTH_LEVELS = 10

FEATURES: tuple[str, ...] = (
    "episode_max",
    "episode_sum",
    "cancel_share",
    "short_life",
    "distance",
    "size",
    "msg_rate",
    "display_share",
    "fill_ratio",
    "wash_pair",
    "collusion",
    "ignition",
    "two_sided",
)

FEATURE_INFO: dict[str, tuple[str, str]] = {
    # feature: (layer, plain-English description used in alert explanations)
    "episode_max": ("temporal", "showed size on one side, got filled on the other, then pulled it"),
    "episode_sum": ("temporal", "repeated display → opposite fill → cancel sequences"),
    "cancel_share": ("statistical", "cancelled most of what it placed before any fill"),
    "short_life": ("statistical", "orders lived much shorter than the market's"),
    "distance": ("statistical", "resting orders sat away from the best price"),
    "size": ("statistical", "orders much larger than the market's typical size"),
    "msg_rate": ("statistical", "sent far more messages than other traders"),
    "display_share": ("temporal", "its resting orders were a large share of visible depth"),
    "fill_ratio": ("statistical", "very few of its orders traded"),
    "wash_pair": ("cross-agent", "most of its volume was with one partner, and theirs with it"),
    "collusion": ("cross-agent", "another trader's fills lined up with its fake display"),
    "ignition": ("temporal", "aggressive burst, then sold into the move it caused"),
    "two_sided": ("statistical", "quoted only one side at a time, unlike a market maker"),
}

# Cross-agent and ignition patterns get a hard guard as well as a weight: if a value is well above
# anything honest traders produced in calibration, the trader is flagged even when the learned
# weights (fitted only on attacks seen so far) don't rate it. This is how families that never
# appeared in training can still be caught.
GUARD_FEATURES: dict[str, float] = {"wash_pair": 0.05, "collusion": 0.1, "ignition": 0.05}
GUARD_SCORE = 0.99

DEFAULT_MODEL_PATH = Path(__file__).with_name("adaptive_model_default.json")
LAB_DIR = Path(__file__).resolve().parents[2] / "data" / "lab"
LATEST_MODEL_PATH = LAB_DIR / "model_latest.json"


# ---- the model ---------------------------------------------------------------------------
@dataclass
class SuspicionModel:
    """Logistic regression over standardised features, plus an alert threshold."""

    weights: dict[str, float]
    bias: float
    mean: dict[str, float]
    scale: dict[str, float]
    threshold: float = 0.5
    critical: float = 0.9
    version: str = "v0"
    trained_on: dict = field(default_factory=dict)
    guards: dict[str, float] = field(default_factory=dict)

    def score(self, x: dict[str, float]) -> float:
        """Probability-like suspicion score in [0, 1]."""
        z = self.bias + sum(self.weights[f] * self._std(f, x.get(f, 0.0)) for f in FEATURES)
        p = 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, z))))
        if self.guard_hits(x):
            p = max(p, GUARD_SCORE)
        return p

    def guard_hits(self, x: dict[str, float]) -> list[str]:
        """Guard features whose value is beyond anything honest traders showed."""
        return [f for f, g in self.guards.items() if x.get(f, 0.0) > g]

    def contributions(self, x: dict[str, float]) -> list[tuple[str, float]]:
        """Each feature's push on the score, largest first (guard hits first of all)."""
        hits = set(self.guard_hits(x))
        parts = [
            (f, (100.0 if f in hits else 0.0) + self.weights[f] * self._std(f, x.get(f, 0.0)))
            for f in FEATURES
        ]
        return sorted(parts, key=lambda p: p[1], reverse=True)

    def _std(self, f: str, v: float) -> float:
        return (v - self.mean.get(f, 0.0)) / (self.scale.get(f, 1.0) or 1.0)

    def to_dict(self) -> dict:
        """Serialise."""
        return {
            "weights": self.weights,
            "bias": self.bias,
            "mean": self.mean,
            "scale": self.scale,
            "threshold": self.threshold,
            "critical": self.critical,
            "version": self.version,
            "trained_on": self.trained_on,
            "guards": self.guards,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SuspicionModel:
        """Deserialise."""
        return cls(
            weights={f: float(data["weights"].get(f, 0.0)) for f in FEATURES},
            bias=float(data["bias"]),
            mean={f: float(data["mean"].get(f, 0.0)) for f in FEATURES},
            scale={f: float(data["scale"].get(f, 1.0)) for f in FEATURES},
            threshold=float(data.get("threshold", 0.5)),
            critical=float(data.get("critical", 0.9)),
            version=str(data.get("version", "v?")),
            trained_on=dict(data.get("trained_on", {})),
            guards={k: float(v) for k, v in data.get("guards", {}).items()},
        )

    @classmethod
    def hand_tuned(cls) -> SuspicionModel:
        """Round-0 model: weights set by hand from first principles, no training data."""
        w = {
            "episode_max": 1.6,
            "episode_sum": 0.8,
            "cancel_share": 0.5,
            "short_life": 0.2,
            "distance": 0.6,
            "size": 0.4,
            "msg_rate": 0.6,
            "display_share": 0.7,
            "fill_ratio": -0.3,
            "wash_pair": 1.2,
            "collusion": 1.2,
            "ignition": 1.0,
            "two_sided": -1.0,
        }
        mean = dict.fromkeys(FEATURES, 0.0)
        scale = dict.fromkeys(FEATURES, 1.0)
        mean.update({"cancel_share": 0.5, "short_life": 0.3, "distance": 1.0, "fill_ratio": 0.5})
        scale.update({"distance": 2.0, "size": 1.0, "msg_rate": 1.0, "display_share": 0.3})
        return cls(w, -4.0, mean, scale, threshold=0.5, critical=0.9, version="v0 (hand-tuned)")

    @classmethod
    def load(cls, path: Path | None = None) -> SuspicionModel:
        """Load a saved model, falling back to the shipped default, then to the hand-tuned one."""
        for candidate in (path, LATEST_MODEL_PATH, DEFAULT_MODEL_PATH):
            if candidate is not None and candidate.exists():
                return cls.from_dict(json.loads(candidate.read_text()))
        return cls.hand_tuned()


def train_model(
    rows: list[tuple[dict[str, float], int]],
    version: str,
    honest_fpr: float = 0.002,
    epochs: int = 300,
    l2: float = 0.01,
    lr: float = 0.3,
) -> SuspicionModel:
    """Fit logistic regression (full-batch gradient descent, class-balanced) and calibrate the
    alert threshold so at most ``honest_fpr`` of honest windows score above it."""
    if not rows:
        return SuspicionModel.hand_tuned()
    n = len(rows)
    mean = {f: sum(r[0].get(f, 0.0) for r in rows) / n for f in FEATURES}
    scale = {}
    for f in FEATURES:
        var = sum((r[0].get(f, 0.0) - mean[f]) ** 2 for r in rows) / n
        scale[f] = math.sqrt(var) or 1.0
    xs = [[(r[0].get(f, 0.0) - mean[f]) / scale[f] for f in FEATURES] for r in rows]
    ys = [r[1] for r in rows]
    pos = sum(ys) or 1
    neg = (n - sum(ys)) or 1
    cw = {1: n / (2 * pos), 0: n / (2 * neg)}
    w = [0.0] * len(FEATURES)
    b = 0.0
    for _ in range(epochs):
        gw = [0.0] * len(FEATURES)
        gb = 0.0
        for x, y in zip(xs, ys, strict=True):
            z = b + sum(wi * xi for wi, xi in zip(w, x, strict=True))
            p = 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, z))))
            g = (p - y) * cw[y]
            gb += g
            for i, xi in enumerate(x):
                gw[i] += g * xi
        b -= lr * gb / n
        w = [wi - lr * (gwi / n + l2 * wi) for wi, gwi in zip(w, gw, strict=True)]
    model = SuspicionModel(
        weights=dict(zip(FEATURES, w, strict=True)),
        bias=b,
        mean=mean,
        scale=scale,
        version=version,
        trained_on={"windows": n, "positive": sum(ys), "honest_fpr_target": honest_fpr},
    )
    for f, margin in GUARD_FEATURES.items():
        top = max((r[0].get(f, 0.0) for r in rows if r[1] == 0), default=0.0)
        model.guards[f] = round(top * 1.2 + margin, 4)
    honest = sorted(model.score(r[0]) for r in rows if r[1] == 0)
    if honest:
        k = min(len(honest) - 1, math.ceil((1 - honest_fpr) * len(honest)))
        model.threshold = min(0.97, max(0.5, honest[k] + 1e-6))
    model.critical = min(0.995, max(0.97, model.threshold + 0.6 * (1 - model.threshold)))
    return model


# ---- per-trader bookkeeping --------------------------------------------------------------
@dataclass
class _Order:
    order_id: str
    pid: str
    side: str
    qty: int
    price: int
    placed: int
    distance: int
    display_share: float
    live_same_side: int
    live_opposite: int
    filled: int = 0


@dataclass
class _Episode:
    ts: int
    side: str
    share: float
    strength: float


class AdaptiveSurveillance:
    """Runs next to the rule engine on the same event log. Raises graded alerts through the rule
    engine (so they appear in the same feed, report and event log) and records every evaluation
    for the benchmark."""

    def __init__(
        self,
        engine: MatchingEngine,
        rules: SurveillanceEngine,
        model: SuspicionModel | None = None,
        exempt: set[str] | None = None,
        enforce: bool = True,
        record: bool = False,
        consecutive: int = 2,
        critical_consecutive: int = 5,
        auto_kill: bool = False,
    ) -> None:
        self.engine = engine
        self.rules = rules
        self.model = model or SuspicionModel.load()
        self.exempt = set(exempt or ())
        self.enforce = enforce
        self.record = record
        # Benchmark runs score silently; live sessions put alerts in the shared feed.
        self.emit_alerts = enforce or not record
        # Pattern-based suspicion goes to review by default. Its benchmark false-alarm rate (about 1
        # in 100 honest traders per session) is too high to kill people automatically; hard limits
        # and the original spoofing rule keep the kill switch.
        self.auto_kill = auto_kill
        self.consecutive = consecutive
        self.critical_consecutive = critical_consecutive
        self._cursor = 0
        self._next_eval = EVAL_EVERY_MS
        self._orders: dict[str, _Order] = {}
        self._live: dict[str, dict[str, _Order]] = defaultdict(dict)
        self._placed: dict[str, deque] = defaultdict(deque)  # (ts, qty, distance, balance)
        self._cancels: dict[str, deque] = defaultdict(deque)  # (ts, unfilled, lifetime, dist)
        self._msgs: dict[str, deque] = defaultdict(deque)  # ts
        # (ts, side, qty, counterparty, aggressive, when our order was placed)
        self._fills: dict[str, deque] = defaultdict(deque)
        self._episodes: dict[str, deque] = defaultdict(deque)
        self._displays: dict[str, deque] = defaultdict(deque)  # (start, end, side, share)
        self._fills_long: dict[str, deque] = defaultdict(deque)
        self._displays_long: dict[str, deque] = defaultdict(deque)
        self._market_trades: deque = deque()  # (ts, qty, aggressor_pid, aggressor_side)
        self._sizes: deque[int] = deque(maxlen=500)
        self._lifetimes: deque[int] = deque(maxlen=500)
        self._streak: dict[str, int] = defaultdict(int)
        self.flagged: dict[str, dict] = {}  # pid -> first flag info
        self.critical: dict[str, dict] = {}
        self.history: list[dict] = []  # per-evaluation records (benchmark)
        self.last_scores: dict[str, float] = {}

    # ---- event intake ------------------------------------------------------------------------
    def process(self, ts_ms: int) -> None:
        """Consume new events; evaluate every 2 seconds."""
        log = self.engine.log
        if self._cursor < log.last_seq:
            for event in log.since(self._cursor):
                self._on_event(event)
            self._cursor = log.last_seq
        if ts_ms >= self._next_eval:
            self._next_eval = ts_ms + EVAL_EVERY_MS
            self._evaluate(ts_ms)

    def _depth(self, side: str) -> int:
        s = Side.BUY if side == "BUY" else Side.SELL
        return sum(q for _, q in self.engine.book.depth(s, DEPTH_LEVELS))

    def _on_event(self, event: Event) -> None:
        p = event.payload
        t = event.type
        if t is EventType.ORDER_ACCEPTED:
            pid = p["participant_id"]
            if pid in self.exempt:
                return
            self._msgs[pid].append(event.ts_ms)
            self._sizes.append(p["qty"])
            if p["type"] != "LIMIT":
                return
            side = p["side"]
            same = p.get("touch_bid") if side == "BUY" else p.get("touch_ask")
            if same is None:
                dist = 0
            else:
                dist = same - p["price_ticks"] if side == "BUY" else p["price_ticks"] - same
            dist = max(0, dist)
            live_same = p["qty"] + sum(
                o.qty - o.filled for o in self._live[pid].values() if o.side == side
            )
            live_opp = sum(o.qty - o.filled for o in self._live[pid].values() if o.side != side)
            depth = self._depth(side)
            share = live_same / max(1, depth) if depth >= live_same else 1.0
            order = _Order(
                p["order_id"],
                pid,
                side,
                p["qty"],
                p["price_ticks"],
                event.ts_ms,
                dist,
                min(1.0, share),
                live_same,
                live_opp,
            )
            self._orders[order.order_id] = order
            self._live[pid][order.order_id] = order
            balance = min(1.0, live_opp / live_same) if live_same else 0.0
            self._placed[pid].append((event.ts_ms, p["qty"], dist, balance))
        elif t is EventType.TRADE:
            qty = p["qty"]
            agg_side = p["aggressor_side"]
            buyer, seller = p["buyer_id"], p["seller_id"]
            aggressor = buyer if agg_side == "BUY" else seller
            self._market_trades.append((event.ts_ms, qty, aggressor, agg_side))
            for pid, side, oid, cpty in (
                (buyer, "BUY", p["buy_order_id"], seller),
                (seller, "SELL", p["sell_order_id"], buyer),
            ):
                if pid in self.exempt:
                    continue
                o = self._orders.get(oid)
                placed = o.placed if o is not None else event.ts_ms
                fill = (event.ts_ms, side, qty, cpty, pid == aggressor, placed)
                self._fills[pid].append(fill)
                self._fills_long[pid].append(fill)
                if o is not None:
                    o.filled += qty
                    if o.filled >= o.qty:
                        self._live[pid].pop(oid, None)
        elif t is EventType.ORDER_CANCELLED:
            pid = p["participant_id"]
            o = self._orders.pop(p["order_id"], None)
            if o is None:
                return
            self._live[pid].pop(o.order_id, None)
            if p["reason"] != "USER" or pid in self.exempt:
                return
            self._msgs[pid].append(event.ts_ms)
            life = event.ts_ms - o.placed
            self._lifetimes.append(life)
            unfilled = o.qty - o.filled
            self._cancels[pid].append((event.ts_ms, unfilled, life, o.distance))
            if o.filled <= 0.1 * o.qty:
                opp_now = sum(
                    x.qty - x.filled for x in self._live[pid].values() if x.side != o.side
                )
                one_sided = max(o.live_opposite, opp_now) < 0.3 * o.live_same_side
                display = (o.placed, event.ts_ms, o.side, o.display_share if one_sided else 0.0)
                self._displays[pid].append(display)
                self._displays_long[pid].append(display)
                self._episode(pid, o, event.ts_ms)

    def _episode(self, pid: str, o: _Order, now: int) -> None:
        """Score one display → opposite fill → cancel sequence."""
        opp = "SELL" if o.side == "BUY" else "BUY"
        f_opp = sum(f[2] for f in self._fills[pid] if f[1] == opp and f[0] >= o.placed)
        if f_opp <= 0:
            return
        # A market maker shows similar size on both sides; a spoofer's fake side dwarfs the real.
        opp_now = sum(x.qty - x.filled for x in self._live[pid].values() if x.side == opp)
        real = max(f_opp, o.live_opposite, opp_now)
        lopsided = max(0.0, min(1.0, math.log2(max(1.0, o.live_same_side / real)) / 2.0))
        strength = o.display_share * lopsided
        if strength > 0:
            self._episodes[pid].append(_Episode(now, o.side, o.display_share, strength))

    # ---- features ----------------------------------------------------------------------------
    def _trim(self, now: int) -> None:
        cut = now - WINDOW_MS
        for store in (self._placed, self._cancels, self._fills):
            for dq in store.values():
                while dq and dq[0][0] < cut:
                    dq.popleft()
        for dq in self._msgs.values():
            while dq and dq[0] < cut:
                dq.popleft()
        for dq in self._episodes.values():
            while dq and dq[0].ts < cut:
                dq.popleft()
        for dq in self._displays.values():
            while dq and dq[0][1] < cut:
                dq.popleft()
        while self._market_trades and self._market_trades[0][0] < cut:
            self._market_trades.popleft()
        long_cut = now - PAIR_WINDOW_MS
        for dq in self._fills_long.values():
            while dq and dq[0][0] < long_cut:
                dq.popleft()
        for dq in self._displays_long.values():
            while dq and dq[0][1] < long_cut:
                dq.popleft()

    def features(self, now: int) -> dict[str, dict[str, float]]:
        """Feature vector for every active trader over the trailing window."""
        self._trim(now)
        # Sorted so results never depend on set ordering (hash seed): runs are reproducible.
        pids = sorted(
            {
                pid
                for store in (self._placed, self._fills, self._msgs)
                for pid, dq in store.items()
                if dq and pid not in self.exempt
            }
        )
        if not pids:
            return {}
        med_size = statistics.median(self._sizes) if self._sizes else 10.0
        med_life = statistics.median(self._lifetimes) if self._lifetimes else 3000.0
        rates = sorted(len(self._msgs[p]) for p in pids)
        med_rate = max(1.0, statistics.median(rates))
        vol: dict[str, float] = {p: sum(f[2] for f in self._fills[p]) for p in pids}
        pair_vol: dict[tuple[str, str], float] = defaultdict(float)
        for p in pids:
            for f in self._fills[p]:
                pair_vol[(p, f[3])] += f[2]
        collusion = self._collusion_scores(pids)
        ignition = self._ignition_scores(pids)
        out: dict[str, dict[str, float]] = {}
        for p in pids:
            placed = self._placed[p]
            cancels = self._cancels[p]
            placed_qty = sum(x[1] for x in placed)
            unfilled = sum(x[1] for x in cancels)
            episodes = self._episodes[p]
            lifetimes = [x[2] for x in cancels]
            dist_w = sum(x[1] * x[3] for x in cancels)
            n_orders = len(placed) + sum(1 for f in self._fills[p] if f[4])
            n_fills = len(self._fills[p])
            wash = 0.0
            if vol[p] >= 50:
                for (a, c), v in pair_vol.items():
                    if a != p or c in self.exempt or vol.get(c, 0) < 50:
                        continue
                    mutual = (v / vol[p]) * (pair_vol.get((c, p), 0) / vol[c])
                    # What chance alone predicts from each side's share of everyone else's volume:
                    # in a market of two traders, trading only with each other is normal.
                    others_p = sum(vol[x] for x in pids if x != p) or 1.0
                    others_c = sum(vol[x] for x in pids if x != c) or 1.0
                    expected = (vol[c] / others_p) * (vol[p] / others_c)
                    wash = max(wash, mutual - expected)
            display = max((o.display_share for o in self._live[p].values()), default=0.0)
            display = max(display, max((d[3] for d in self._displays[p]), default=0.0))
            out[p] = {
                "episode_max": max((e.strength for e in episodes), default=0.0),
                "episode_sum": min(3.0, sum(e.strength for e in episodes)),
                "cancel_share": unfilled / placed_qty if placed_qty else 0.0,
                "short_life": (
                    max(0.0, 1.0 - statistics.median(lifetimes) / max(1.0, med_life))
                    if lifetimes
                    else 0.0
                ),
                "distance": dist_w / unfilled if unfilled else 0.0,
                "size": (
                    math.log(max(1e-6, (placed_qty / len(placed)) / max(1.0, med_size)))
                    if placed
                    else 0.0
                ),
                "msg_rate": math.log((len(self._msgs[p]) + 1) / (med_rate + 1)),
                "display_share": display,
                "fill_ratio": min(1.0, n_fills / n_orders) if n_orders else 0.0,
                "wash_pair": wash,
                "collusion": collusion.get(p, 0.0),
                "ignition": ignition.get(p, 0.0),
                "two_sided": statistics.median(x[3] for x in placed) if placed else 0.0,
            }
        return out

    def _collusion_scores(self, pids: list[str]) -> dict[str, float]:
        """How strongly another trader's passive fills cluster inside this trader's displays
        on the opposite side, compared with that trader's fills the rest of the time."""
        scores: dict[str, float] = defaultdict(float)
        for p in pids:
            # Painters show size and barely trade; anyone who trades is covered by episodes.
            displays = [d for d in self._displays_long[p] if d[3] >= 0.2]
            if len(displays) < 2 or len(self._fills_long[p]) > 3:
                continue
            span = sum(d[1] - d[0] for d in displays)
            if span <= 0:
                continue
            for q in pids:
                if q == p:
                    continue
                inside = 0
                total = 0
                for ts, side, qty, _, aggressive, placed in self._fills_long[q]:
                    if aggressive:
                        continue
                    total += qty
                    for start, end, dside, _ in displays:
                        # the partner's order went up after the display did, and filled during it
                        if start <= placed and start <= ts <= end and side != dside:
                            inside += qty
                            break
                if inside < 30 or total == 0:
                    continue
                share_time = min(1.0, span / PAIR_WINDOW_MS)
                concentration = inside / total
                lift = concentration / max(0.05, share_time)
                # A partner trades almost only while the display is up; honest makers also get
                # filled then (the display moves the market) but trade the rest of the time too.
                score = max(0.0, math.log(lift)) * max(0.0, concentration - 0.5) * 2
                scores[p] = max(scores[p], score)
                scores[q] = max(scores[q], score)
        return scores

    def _ignition_scores(self, pids: list[str]) -> dict[str, float]:
        """An aggressive burst that dominates market volume, followed by passive fills on the
        other side (selling into the move)."""
        scores: dict[str, float] = {}
        trades = list(self._market_trades)
        if not trades:
            return scores
        for p in pids:
            fills = self._fills[p]
            bursts = [(f[0], f[1], f[2]) for f in fills if f[4]]
            if not bursts:
                continue
            best = 0.0
            for ts0, side0, _ in bursts:
                mine = sum(q for ts, s, q in bursts if ts0 <= ts <= ts0 + 1000 and s == side0)
                market = sum(q for ts, q, _, _ in trades if ts0 <= ts <= ts0 + 1000)
                if mine < 80 or market == 0:
                    continue
                unload = sum(f[2] for f in fills if f[1] != side0 and ts0 < f[0] <= ts0 + 12_000)
                best = max(best, (mine / market) * min(1.0, unload / mine))
            scores[p] = best
        return scores

    # ---- evaluation and alerts ----------------------------------------------------------------
    def _evaluate(self, now: int) -> None:
        feats = self.features(now)
        if len(feats) < MIN_TRADERS:
            # Comparing a trader with "the market" means nothing with only a few traders.
            return
        for pid, x in feats.items():
            s = self.model.score(x)
            self.last_scores[pid] = s
            if self.record:
                self.history.append({"ts": now, "pid": pid, "x": x, "score": s})
            if s >= self.model.threshold:
                self._streak[pid] += 1
            else:
                self._streak[pid] = 0
            streak = self._streak[pid]
            if streak >= self.consecutive and pid not in self.flagged:
                self.flagged[pid] = {"ts": now, "score": s}
                self._alert(now, pid, x, s, Severity.WARN)
            if (
                s >= self.model.critical
                and streak >= self.critical_consecutive
                and pid not in self.critical
            ):
                self.critical[pid] = {"ts": now, "score": s}
                self._alert(now, pid, x, s, Severity.CRITICAL)

    def _alert(self, now: int, pid: str, x: dict, s: float, sev: Severity) -> None:
        top = [(f, c) for f, c in self.model.contributions(x) if c > 0][:3]
        reasons = "; ".join(FEATURE_INFO[f][1] for f, _ in top) or "unusual overall pattern"
        layers = sorted({FEATURE_INFO[f][0] for f, _ in top})
        evidence = {
            "suspicion": round(s, 3),
            "threshold": round(self.model.threshold, 3),
            "model": self.model.version,
            "layers": layers,
            "top_signals": [
                {
                    "feature": f,
                    "layer": FEATURE_INFO[f][0],
                    "push": round(c, 2),
                    "value": round(x.get(f, 0.0), 3),
                }
                for f, c in top
            ],
            "window_s": WINDOW_MS // 1000,
        }
        kill = sev is Severity.CRITICAL and self.enforce and self.auto_kill
        text = (
            f"Suspicion {s:.2f} (threshold {self.model.threshold:.2f}) at {fmt_clock(now)}: "
            f"{reasons}."
        )
        if sev is Severity.CRITICAL:
            text += " Sustained high-confidence pattern." + (
                " Kill switch activated." if kill else " Sent for review."
            )
        if self.emit_alerts:
            self.rules._raise(now, pid, Rule.SUSPICION, sev, text, evidence, kill=kill)
