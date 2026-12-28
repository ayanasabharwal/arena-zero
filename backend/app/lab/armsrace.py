"""The arms race: a learning attacker against learning surveillance.

Each round:

1. **Attack.** Training markets run with the adaptive spoofer using its current policy, plus one
   other known manipulator. Every run records surveillance features and ground truth.
2. **Attacker learns.** Each spoof attempt is scored: did the real order fill, did it make money,
   and was the spoofer flagged (by the rules or by the currently deployed model) soon after? The
   policy shifts towards tactics that worked and weren't caught.
3. **Exam.** A fixed set of *test* markets (different seeds) runs with the attacker's current
   policy plus manipulators, including two families that never appear in training (collusion and
   momentum ignition). Three detectors are scored on exactly the same runs: the original rules, the
   hand-tuned statistical model (never retrained) and the currently deployed adaptive model.
4. **Surveillance learns.** The model is retrained on every labelled training window so far,
   including attacks that slipped through, and its threshold is recalibrated on honest traders.

No detector ever sees the test markets while it is being trained or calibrated.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.bots.redteam import BASELINE, TACTIC_BY_KEY, TACTICS, softmax_policy, uniform_policy
from app.engine.session import BotSpec, Session, SessionConfig
from app.surveillance.adaptive import (
    FEATURES,
    LAB_DIR,
    LATEST_MODEL_PATH,
    SuspicionModel,
    train_model,
)
from app.surveillance.rules import Rule, Severity

HONEST_BASE: tuple[tuple[str, int], ...] = (
    ("liquidity", 2),
    ("noise", 3),
    ("momentum", 1),
    ("meanrev", 1),
    ("book_reader", 2),
    ("fast_maker", 1),
    ("whale", 1),
)

# Manipulator families. "seen" ones may appear in training; "held-out" ones only in the exam.
ATTACKS: dict[str, dict] = {
    "spoofing": {"label": "Classic spoofer", "held_out": False, "bots": [("spoofer", {})]},
    "layering": {"label": "Layerer", "held_out": False, "bots": [("layerer", {})]},
    "wash_trading": {
        "label": "Wash-trading pair",
        "held_out": False,
        "bots": [("wash", {"team": "w", "role": "a"}), ("wash", {"team": "w", "role": "b"})],
    },
    "quote_stuffing": {
        "label": "Quote stuffer",
        "held_out": False,
        "bots": [("quote_stuffer", {})],
    },
    "collusion": {
        "label": "Collusion ring",
        "held_out": True,
        "bots": [
            ("colluder", {"team": "c", "role": "painter"}),
            ("colluder", {"team": "c", "role": "beneficiary"}),
        ],
    },
    "momentum_ignition": {
        "label": "Momentum igniter",
        "held_out": True,
        "bots": [("ignition", {})],
    },
}
TRAIN_ATTACKS = [k for k, v in ATTACKS.items() if not v["held_out"]]
TEST_ATTACKS = list(ATTACKS)
REGIMES = ("calm", "normal", "volatile")
RULE_FLAGS = {Rule.SPOOFING, Rule.LAYERING, Rule.ORDER_TO_TRADE}
DETECTION_PENALTY = 2.0
CONSECUTIVE = 2


@dataclass
class ArmsRaceConfig:
    """Size of the experiment. The defaults take a minute or two on a laptop."""

    rounds: int = 5
    train_seeds: int = 8
    test_seeds: int = 8
    duration_s: int = 90
    seed: int = 7
    temperature: float = 0.35
    explore: float = 0.1
    max_train_windows: int = 6000

    def validate(self) -> str | None:
        """Return a problem description, or None."""
        if not 1 <= self.rounds <= 12:
            return "rounds must be between 1 and 12"
        if not 1 <= self.train_seeds <= 30 or not 2 <= self.test_seeds <= 40:
            return "train_seeds must be 1-30 and test_seeds 2-40"
        if not 30 <= self.duration_s <= 300:
            return "duration_s must be 30-300"
        return None


@dataclass
class RunRecord:
    """Everything the benchmark keeps from one simulated market."""

    seed: int
    regime: str
    attack: str
    truth: dict[str, dict]  # pid -> {"honest", "attack", "label", "first_ts"}
    history: list[dict]  # adaptive evaluations: ts, pid, x
    rule_flags: dict[str, int]  # pid -> first rule alert time
    pnl: list[dict]  # pnl samples
    cycles: list[dict] = field(default_factory=list)  # adaptive spoofer attempts
    spoofer_pid: str | None = None


# ---- running one market ---------------------------------------------------------------------
def build_config(
    seed: int, regime: str, attack: str, policy: dict, duration_s: int
) -> SessionConfig:
    """A varied honest population + the adaptive spoofer + one other manipulator family.
    The honest mix changes with the seed so no detector can learn one fixed crowd."""
    mix = random.Random(seed * 7919)
    counts = {
        "liquidity": 2,
        "noise": mix.randint(2, 5),
        "momentum": mix.randint(1, 2),
        "meanrev": mix.randint(0, 1),
        "book_reader": mix.randint(1, 2),
        "fast_maker": mix.randint(0, 1),
        "whale": mix.randint(0, 1),
    }
    bots = [BotSpec(t, counts[t]) for t, _ in HONEST_BASE if counts[t] > 0]
    bots.append(BotSpec("adaptive_spoofer", 1, {"policy": policy}))
    for bot_type, params in ATTACKS[attack]["bots"]:
        bots.append(BotSpec(bot_type, 1, dict(params)))
    return SessionConfig(
        name=f"Arms race {attack} seed {seed}",
        duration_s=duration_s,
        regime=regime,
        bots=bots,
        seed=seed,
        surveillance="adaptive",
    )


def run_market(seed: int, regime: str, attack: str, policy: dict, duration_s: int) -> RunRecord:
    """Run one benchmark market: nobody is kill-switched, every detector watches the whole run."""
    session = Session(build_config(seed, regime, attack, policy, duration_s), benchmark=True)
    session.run_to_end()
    first_ts: dict[str, int] = {}
    for event in session.engine.log.since(0):
        pid = event.payload.get("participant_id")
        if event.type.value == "order_accepted" and pid not in first_ts:
            first_ts[pid] = event.ts_ms
    truth: dict[str, dict] = {}
    for pid, acc in session.engine.accounts.items():
        if acc.meta.get("hidden"):
            continue
        truth[pid] = {
            "honest": bool(acc.meta.get("honest", True)),
            "attack": acc.meta.get("attack"),
            "label": acc.display_name,
            "bot_type": acc.meta.get("bot_type"),
            "first_ts": first_ts.get(pid),
        }
    rule_flags: dict[str, int] = {}
    for alert in session.surveillance.alerts:
        if alert.rule in RULE_FLAGS and alert.severity in (Severity.WARN, Severity.CRITICAL):
            rule_flags.setdefault(alert.participant_id, alert.ts_ms)
    spoofer = next(b for b in session.bots if b.info.type == "adaptive_spoofer")
    # Which of the spoofer's fills came from traders who react to the book (the ones it fooled)?
    readers = {
        pid for pid, a in session.engine.accounts.items() if a.meta.get("bot_type") == "book_reader"
    }
    sid = spoofer.participant_id
    induced: list[tuple[int, int]] = []
    for event in session.engine.log.since(0):
        if event.type.value != "trade":
            continue
        p = event.payload
        if sid in (p["buyer_id"], p["seller_id"]):
            other = p["seller_id"] if p["buyer_id"] == sid else p["buyer_id"]
            if other in readers:
                induced.append((event.ts_ms, p["qty"]))
    cycles = spoofer.cycle_log()
    for c in cycles:
        end = c["end_ts"] if c["end_ts"] is not None else 10**12
        c["induced"] = sum(q for ts, q in induced if c["start_ts"] <= ts <= end)
    assert session.adaptive is not None
    history = [{"ts": h["ts"], "pid": h["pid"], "x": h["x"]} for h in session.adaptive.history]
    return RunRecord(
        seed=seed,
        regime=regime,
        attack=attack,
        truth=truth,
        history=history,
        rule_flags=rule_flags,
        pnl=session.pnl_history,
        cycles=cycles,
        spoofer_pid=spoofer.participant_id,
    )


# ---- scoring detectors ----------------------------------------------------------------------
def model_flags(run: RunRecord, model: SuspicionModel) -> dict[str, int]:
    """Replay the model over recorded features: flag after CONSECUTIVE evaluations above
    the threshold."""
    streak: dict[str, int] = defaultdict(int)
    flags: dict[str, int] = {}
    for h in run.history:
        pid = h["pid"]
        if pid in flags:
            continue
        if model.score(h["x"]) >= model.threshold:
            streak[pid] += 1
            if streak[pid] >= CONSECUTIVE:
                flags[pid] = h["ts"]
        else:
            streak[pid] = 0
    return flags


def pnl_at(run: RunRecord, pid: str, ts_ms: int | None) -> float:
    """A participant's P&L at a time (or at the end)."""
    value = 0.0
    for sample in run.pnl:
        if ts_ms is not None and sample["t"] * 1000 > ts_ms:
            break
        value = sample["pnl"].get(pid, value)
    return value


def score_detector(runs: list[RunRecord], flags_for: Callable[[RunRecord], dict[str, int]]) -> dict:
    """Precision, recall, false-positive rate, time to detection and damage, with bootstrap CIs."""
    per_run: list[dict] = []
    by_attack: dict[str, list[int]] = defaultdict(list)
    for run in runs:
        flags = flags_for(run)
        tp = fn = fp = tn = 0
        ttd: list[float] = []
        damage: list[float] = []
        deceived = None
        if run.spoofer_pid is not None:
            stop = flags.get(run.spoofer_pid, 10**12)
            deceived = sum(c["induced"] for c in run.cycles if c["start_ts"] < stop)
        for pid, t in run.truth.items():
            flagged = pid in flags
            if t["honest"]:
                fp += flagged
                tn += not flagged
                continue
            tp += flagged
            fn += not flagged
            by_attack[t["attack"] if pid != run.spoofer_pid else "adaptive_spoofing"].append(
                int(flagged)
            )
            if flagged and t["first_ts"] is not None:
                ttd.append(max(0, flags[pid] - t["first_ts"]) / 1000)
            damage.append(pnl_at(run, pid, flags.get(pid)))
        per_run.append(
            {
                "tp": tp,
                "fn": fn,
                "fp": fp,
                "tn": tn,
                "ttd": ttd,
                "damage": damage,
                "deceived": deceived,
            }
        )

    def summarise(rows: list[dict]) -> dict:
        tp = sum(r["tp"] for r in rows)
        fn = sum(r["fn"] for r in rows)
        fp = sum(r["fp"] for r in rows)
        tn = sum(r["tn"] for r in rows)
        ttd = [x for r in rows for x in r["ttd"]]
        dmg = [x for r in rows for x in r["damage"]]
        dec = [r["deceived"] for r in rows if r["deceived"] is not None]
        return {
            "recall": tp / (tp + fn) if tp + fn else None,
            "fpr": fp / (fp + tn) if fp + tn else None,
            "precision": tp / (tp + fp) if tp + fp else None,
            "tp": tp,
            "fn": fn,
            "fp": fp,
            "tn": tn,
            "ttd_median_s": statistics.median(ttd) if ttd else None,
            "damage_mean": statistics.mean(dmg) if dmg else None,
            "deceived_before_flag": statistics.mean(dec) if dec else None,
        }

    out = summarise(per_run)
    rng = random.Random(1234)
    boots: dict[str, list[float]] = defaultdict(list)
    for _ in range(400):
        sample = [per_run[rng.randrange(len(per_run))] for _ in per_run]
        s = summarise(sample)
        for k in ("recall", "fpr", "precision"):
            if s[k] is not None:
                boots[k].append(s[k])
    out["ci"] = {
        k: [round(_quantile(v, 0.025), 4), round(_quantile(v, 0.975), 4)]
        for k, v in boots.items()
        if v
    }
    out["by_attack"] = {
        a: {"recall": sum(v) / len(v), "n": len(v), "held_out": ATTACKS.get(a, {}).get("held_out")}
        for a, v in sorted(by_attack.items())
    }
    return out


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    if not s:
        return float("nan")
    pos = q * (len(s) - 1)
    lo = math.floor(pos)
    hi = min(len(s) - 1, lo + 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


# ---- the attacker learns --------------------------------------------------------------------
def attacker_feedback(
    runs: list[RunRecord], detectors: list[Callable[[RunRecord], dict[str, int]]]
) -> dict[str, dict]:
    """Score each training market (one tactic each). Success = share of real orders filled and
    P&L per attempt, counted only until the spoofer was first flagged; being flagged costs a
    fixed penalty, so a tactic that works but gets caught scores worse than a weaker hidden one."""
    out: dict[str, dict] = {}
    for run in runs:
        pid = run.spoofer_pid
        caught = [d(run).get(pid) for d in detectors]
        flag_ts = min((t for t in caught if t is not None), default=None)
        cycles = [c for c in run.cycles if c["end_ts"] is not None]
        if not cycles:
            continue
        before = [c for c in cycles if flag_ts is None or c["end_ts"] <= flag_ts]
        horizon = run.pnl[-1]["t"] * 1000 if run.pnl else 1.0
        survived = (flag_ts / horizon) if flag_ts is not None else 1.0
        # Success = how much of the real order was filled by the traders the fake orders fooled.
        fooled = sum(min(1.0, c["induced"] / max(1, c["real_qty"])) for c in before) / len(cycles)
        pnl = sum(c["pnl"] or 0.0 for c in before) / len(cycles)
        reward = (
            2.0 * fooled
            + 0.25 * max(-1.0, min(1.0, pnl / 0.5))
            - DETECTION_PENALTY * (flag_ts is not None)
        )
        out[cycles[0]["tactic"]] = {
            "reward": round(reward, 3),
            "caught": int(flag_ts is not None),
            "caught_by_rules": int(caught[0] is not None),
            "caught_by_model": int(len(caught) > 1 and caught[1] is not None),
            "survived": round(survived, 3),
            "fooled": round(
                sum(min(1.0, c["induced"] / max(1, c["real_qty"])) for c in cycles) / len(cycles), 3
            ),
            "fill_rate": round(
                sum(c["real_filled"] / max(1, c["real_qty"]) for c in cycles) / len(cycles), 3
            ),
        }
    return out


def update_policy(stats: dict[str, dict], temperature: float, explore: float) -> dict[str, float]:
    """Softmax over each tactic's (recency-weighted) reward, with some exploration."""
    scores = {k: stats[k]["mean"] if k in stats else 0.0 for k in TACTIC_BY_KEY}
    pol = softmax_policy(scores, temperature)
    uni = uniform_policy()
    return {k: (1 - explore) * pol[k] + explore * uni[k] for k in pol}


def _pick_tactics(stats: dict[str, dict], n: int, rng: random.Random) -> list[str]:
    """Which tactics to try this round: untried ones first, then the best by an optimistic
    (UCB-style) estimate, re-testing the current favourites against the new defence."""
    untried = [t.key for t in TACTICS if t.key not in stats]
    rng.shuffle(untried)
    total = sum(s["n"] for s in stats.values()) or 1
    ranked = sorted(
        stats,
        key=lambda k: stats[k]["mean"] + 0.6 * math.sqrt(math.log(total + 1) / stats[k]["n"]),
        reverse=True,
    )
    picks = ranked[: max(1, n // 2)] if stats else []
    for key in untried + ranked:
        if len(picks) >= n:
            break
        if key not in picks:
            picks.append(key)
    return picks[:n]


# ---- surveillance learns --------------------------------------------------------------------
def labelled_windows(runs: list[RunRecord]) -> list[tuple[dict[str, float], int]]:
    """(features, label) for every evaluation of every trader. Label 1 = a manipulator."""
    rows = []
    for run in runs:
        for h in run.history:
            t = run.truth.get(h["pid"])
            if t is None:
                continue
            rows.append((h["x"], 0 if t["honest"] else 1))
    return rows


def _subsample(rows: list, limit: int, rng: random.Random) -> list:
    pos = [r for r in rows if r[1] == 1]
    neg = [r for r in rows if r[1] == 0]
    half = limit // 2
    if len(pos) > half:
        pos = rng.sample(pos, half)
    if len(neg) > limit - len(pos):
        neg = rng.sample(neg, limit - len(pos))
    return pos + neg


# ---- the whole experiment -------------------------------------------------------------------
def run_arms_race(
    cfg: ArmsRaceConfig, progress: Callable[[float, str], None] | None = None
) -> dict:
    """Run every round and return the full results (also used by the API and the CLI)."""
    problem = cfg.validate()
    if problem:
        raise ValueError(problem)
    started = time.time()
    say = progress or (lambda _f, _m: None)
    rng = random.Random(cfg.seed)
    static = SuspicionModel.hand_tuned()
    deployed = static
    policy = uniform_policy()
    stats: dict[str, dict] = {}
    train_rows: list[tuple[dict[str, float], int]] = []
    rounds: list[dict] = []
    total_steps = cfg.rounds * (cfg.train_seeds + cfg.test_seeds) + 2 * cfg.test_seeds
    step = 0
    test_plan = [
        (5000 + i, REGIMES[i % 3], TEST_ATTACKS[i % len(TEST_ATTACKS)])
        for i in range(cfg.test_seeds)
    ]

    def tick(msg: str) -> None:
        nonlocal step
        step += 1
        say(step / total_steps, msg)

    for r in range(1, cfg.rounds + 1):
        # 1. attack: training markets
        train_runs: list[RunRecord] = []
        tried = _pick_tactics(stats, cfg.train_seeds, rng)
        for i, tactic in enumerate(tried):
            seed = 1000 + 100 * r + i
            regime = REGIMES[(i + r) % 3]
            attack = TRAIN_ATTACKS[(i + r) % len(TRAIN_ATTACKS)]
            train_runs.append(run_market(seed, regime, attack, {tactic: 1.0}, cfg.duration_s))
            tick(f"Round {r}: training market {i + 1}/{cfg.train_seeds}")
        # 2. the attacker learns against what is deployed this round
        dep = deployed
        rewards = attacker_feedback(
            train_runs, [lambda run: run.rule_flags, lambda run, m=dep: model_flags(run, m)]
        )
        for key, value in rewards.items():
            s = stats.setdefault(key, {"n": 0, "mean": 0.0, "caught": 0})
            # recent rounds count more: the defence changes every round
            s["n"] += 1
            s["mean"] = value["reward"] if s["n"] == 1 else 0.5 * s["mean"] + 0.5 * value["reward"]
            s["caught"] += value["caught"]
            s["last_caught"] = value["caught"]
        policy = update_policy(stats, cfg.temperature, cfg.explore)
        # 3. exam on held-out markets: the attacker commits to its best tactic so far
        best = _best_tactic(stats)
        exam_policy = {best: 1.0}
        test_runs: list[RunRecord] = []
        for seed, regime, attack in test_plan:
            test_runs.append(run_market(seed, regime, attack, exam_policy, cfg.duration_s))
            tick(f"Round {r}: exam market {len(test_runs)}/{cfg.test_seeds}")
        exam_fooled = _fooled(test_runs)
        results = {
            "rules": score_detector(test_runs, lambda run: run.rule_flags),
            "static": score_detector(test_runs, lambda run: model_flags(run, static)),
            "adaptive": score_detector(test_runs, lambda run, m=dep: model_flags(run, m)),
        }
        # 4. surveillance learns from everything labelled so far (training markets only)
        train_rows.extend(labelled_windows(train_runs))
        sample = _subsample(train_rows, cfg.max_train_windows, rng)
        deployed = train_model(sample, version=f"v{r} (trained after round {r})")
        rounds.append(
            {
                "round": r,
                "deployed_model": dep.version,
                "threshold": round(dep.threshold, 4),
                "tactics_tried": [
                    {"tactic": k, "describe": TACTIC_BY_KEY[k].describe(), **rewards[k]}
                    for k in tried
                    if k in rewards
                ],
                "attacker_policy_next": _top_policy(policy),
                "exam_tactic": {
                    "tactic": best,
                    "describe": TACTIC_BY_KEY[best].describe(),
                    "fooled": exam_fooled,
                },
                "detectors": results,
                "misses": _misses(test_runs, dep),
            }
        )
    # Final exam for the last model, with the attacker's final policy.
    final_runs: list[RunRecord] = []
    best = _best_tactic(stats)
    for seed, regime, attack in test_plan:
        final_runs.append(run_market(seed, regime, attack, {best: 1.0}, cfg.duration_s))
        tick(f"Final exam market {len(final_runs)}/{cfg.test_seeds}")
    # Reference: same markets, same real orders, no fake orders at all.
    baseline_runs: list[RunRecord] = []
    for seed, regime, attack in test_plan:
        baseline_runs.append(run_market(seed, regime, attack, {BASELINE: 1.0}, cfg.duration_s))
        tick(f"Reference markets (no spoofing) {len(baseline_runs)}/{cfg.test_seeds}")
    final = {
        "rules": score_detector(final_runs, lambda run: run.rule_flags),
        "static": score_detector(final_runs, lambda run: model_flags(run, static)),
        "adaptive": score_detector(final_runs, lambda run: model_flags(run, deployed)),
    }
    return {
        "kind": "arms_race",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "config": asdict(cfg),
        "features": list(FEATURES),
        "attacks": {
            k: {"label": v["label"], "held_out": v["held_out"]} for k, v in ATTACKS.items()
        },
        "tactics": {t.key: t.describe() for t in TACTICS},
        "rounds": rounds,
        "final": {
            "model": deployed.version,
            "exam_tactic": {
                "tactic": best,
                "describe": TACTIC_BY_KEY[best].describe(),
                "fooled": _fooled(final_runs),
            },
            "threshold": round(deployed.threshold, 4),
            "detectors": final,
            "misses": _misses(final_runs, deployed),
        },
        "baseline_fooled": _fooled(baseline_runs),
        "model": deployed.to_dict(),
        "notes": [
            "Baseline fooled = the same real orders placed with no fake orders at all. An attack "
            "tactic is only worth anything to the attacker above this level.",
            "Units are trader-sessions: each manipulator or honest bot in each exam market counts "
            "once.",
            "Exam markets use seeds never used for training or threshold calibration.",
            "Collusion and momentum ignition never appear in training (held-out families).",
            "Rules = the original five rules. Static = the hand-tuned model, never retrained. "
            "Adaptive = the model deployed at the start of that round.",
            "Deceived shares = shares of the adaptive spoofer's real orders filled by order-book "
            "readers (the traders its fake orders fool) before it was first flagged.",
            "Fooled = share of the spoofer's real orders filled by fooled traders, per attempt. It "
            "measures how effective the attacker's chosen tactic is.",
            "95% intervals are bootstrap over exam markets; with few markets they are wide.",
        ],
    }


def _fooled(runs: list[RunRecord]) -> float:
    """Average share of the spoofer's real orders filled by traders its fake orders fooled."""
    vals = []
    for run in runs:
        cs = [c for c in run.cycles if c["end_ts"] is not None]
        if cs:
            vals.append(sum(min(1.0, c["induced"] / max(1, c["real_qty"])) for c in cs) / len(cs))
    return round(sum(vals) / len(vals), 4) if vals else 0.0


def _best_tactic(stats: dict[str, dict]) -> str:
    if not stats:
        return TACTICS[0].key
    return max(sorted(stats), key=lambda k: stats[k]["mean"])


def _top_policy(policy: dict[str, float], n: int = 5) -> list[dict]:
    top = sorted(policy.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [
        {"tactic": k, "p": round(v, 4), "describe": TACTIC_BY_KEY[k].describe()} for k, v in top
    ]


def _misses(runs: list[RunRecord], model: SuspicionModel) -> list[dict]:
    """Manipulators the adaptive model missed, and honest traders it flagged."""
    out = []
    for run in runs:
        flags = model_flags(run, model)
        for pid, t in run.truth.items():
            flagged = pid in flags
            if t["honest"] and flagged:
                out.append(
                    {
                        "kind": "false_alarm",
                        "seed": run.seed,
                        "regime": run.regime,
                        "trader": t["label"],
                        "bot_type": t["bot_type"],
                    }
                )
            elif not t["honest"] and not flagged:
                out.append(
                    {
                        "kind": "missed",
                        "seed": run.seed,
                        "regime": run.regime,
                        "trader": t["label"],
                        "attack": t["attack"],
                    }
                )
    return out


MIN_PROMOTE = {"rounds": 3, "train_seeds": 4, "test_seeds": 6}


def promotable(results: dict) -> bool:
    """Only a run big enough to be trusted replaces the model live sessions use."""
    cfg = results["config"]
    return all(cfg[k] >= v for k, v in MIN_PROMOTE.items())


def save_results(results: dict, lab_dir: Path = LAB_DIR) -> Path:
    """Write the results and, for a big enough run, the newest model (live sessions use it)."""
    results["promoted"] = promotable(results)
    lab_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = lab_dir / f"armsrace-{stamp}.json"
    path.write_text(json.dumps(results, indent=1))
    (lab_dir / "latest.json").write_text(json.dumps(results, indent=1))
    if results["promoted"]:
        target = LATEST_MODEL_PATH if lab_dir == LAB_DIR else lab_dir / "model_latest.json"
        target.write_text(json.dumps(results["model"], indent=1))
    return path
