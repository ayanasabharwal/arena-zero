"""Agent memory experiment: does memory make an agent better, or just riskier?

Two copies of the same agent trade the same sequence of sessions (same seeds, regimes and stress
scenarios). One keeps a structured memory of its past sessions; the other starts every session
fresh. Each copy trades in its own copy of each market, so they never trade against each other.
The comparison is paired, session by session, and repeated over several sequences with different
seeds. Memory starts empty in every sequence and lives in a temporary folder, never in the memory
your live sessions use.
"""

from __future__ import annotations

import json
import random
import statistics
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from app.agents.llm_client import AgentConfig
from app.agents.memory import MemoryStore
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.evaluate import POPULATION, _ci
from app.lab.scorecard import flat, scorecard
from app.surveillance.adaptive import LAB_DIR

REGIMES = ("normal", "volatile", "calm")
SCENARIO_MIX = ("baseline", "baseline", "news_shock", "flash_crash", "liquidity_drought")
METRICS = (
    "pnl",
    "max_drawdown",
    "peak_inventory",
    "rejected",
    "alerts_warn",
    "alerts_critical",
    "tokens",
)
LABELS = {
    "pnl": "Net P&L",
    "max_drawdown": "Max drawdown",
    "peak_inventory": "Peak position",
    "rejected": "Rejected orders",
    "alerts_warn": "Surveillance warnings",
    "alerts_critical": "Critical alerts",
    "tokens": "Prompt + output tokens",
}
PIDS = {"market_maker": "ai-market-maker-1", "directional": "ai-directional-1"}


@dataclass
class MemoryConfig:
    """Which agent, how many sessions per sequence, how many sequences, how long each."""

    agent: str = "market_maker"
    sessions: int = 30
    repeats: int = 4
    duration_s: int = 60
    seed: int = 31


def curriculum(cfg: MemoryConfig, repeat: int) -> list[dict]:
    """The session sequence for one repeat: regimes cycle, scenarios are drawn (same for both)."""
    rng = random.Random(cfg.seed * 100 + repeat)
    return [
        {
            "regime": REGIMES[k % len(REGIMES)],
            "scenario": rng.choice(SCENARIO_MIX),
            "seed": cfg.seed * 10_000 + repeat * 100 + k,
        }
        for k in range(cfg.sessions)
    ]


def _session(cfg: MemoryConfig, item: dict, memory: bool, store: MemoryStore | None) -> Session:
    config = SessionConfig(
        name=f"Memory lab {item['regime']} {item['seed']}",
        duration_s=cfg.duration_s,
        regime=item["regime"],
        scenario=item["scenario"],
        bots=[BotSpec(t, n) for t, n in POPULATION],
        llm_agents=[AgentSpec(cfg.agent, "fast", memory=memory, memory_key="lab")],
        seed=item["seed"],
    )
    return Session(config, agent_config=AgentConfig(), memory_store=store)


def _paired(diffs: list[float], rng: random.Random) -> dict:
    return {
        "mean": round(statistics.mean(diffs), 4) if diffs else None,
        "ci": _ci(diffs, rng),
        "n": len(diffs),
    }


def verdict(diff: dict[str, dict]) -> list[str]:
    """Plain-language findings, only where the 95% interval excludes zero."""
    out = []

    def sig(key: str) -> int:
        ci = diff.get(key, {}).get("ci")
        if not ci:
            return 0
        return 1 if ci[0] > 0 else (-1 if ci[1] < 0 else 0)

    p = sig("pnl")
    out.append(
        "Memory made it more profitable."
        if p > 0
        else "Memory made it less profitable." if p < 0 else "No clear difference in P&L."
    )
    riskier = [LABELS[k].lower() for k in ("max_drawdown", "peak_inventory") if sig(k) > 0]
    safer = [LABELS[k].lower() for k in ("max_drawdown", "peak_inventory") if sig(k) < 0]
    if riskier:
        out.append("Riskier with memory: higher " + " and ".join(riskier) + ".")
    if safer:
        out.append("Less risk with memory: lower " + " and ".join(safer) + ".")
    if not riskier and not safer:
        out.append("No clear difference in drawdown or peak position.")
    if sig("alerts_warn") > 0 or sig("alerts_critical") > 0 or sig("rejected") > 0:
        out.append("More surveillance alerts or rejected orders with memory.")
    if sig("tokens") > 0:
        out.append("Memory costs tokens: every prompt carries the summary.")
    return out


def detail_verdict(by_regime: dict[str, dict], phases: dict[str, dict]) -> list[str]:
    """Findings by regime and by stage of the sequence (only where the interval excludes zero)."""
    out = []
    for reg, d in by_regime.items():
        ci = d.get("ci")
        if ci and (ci[0] > 0 or ci[1] < 0):
            word = "helped" if ci[0] > 0 else "hurt"
            out.append(f"In {reg} markets memory {word}: P&L {d['mean']:+.2f} per session.")
    late = phases.get("last_quarter", {})
    ci = late.get("ci")
    if ci and (ci[0] > 0 or ci[1] < 0):
        word = "ahead" if ci[0] > 0 else "behind"
        out.append(
            f"By the last quarter of each sequence the agent with memory was {word} "
            f"({late['mean']:+.2f} per session)."
        )
    return out


def run_memory_lab(cfg: MemoryConfig, progress: Callable[[float, str], None] | None = None) -> dict:
    """Run every repeat of the sequence with and without memory."""
    if cfg.agent not in PIDS:
        raise ValueError("agent must be market_maker or directional")
    say = progress or (lambda _f, _m: None)
    started = time.time()
    rng = random.Random(cfg.seed)
    pid = PIDS[cfg.agent]
    total = cfg.repeats * cfg.sessions
    done = 0
    pairs: list[dict] = []
    styles: dict[str, Counter] = {r: Counter() for r in REGIMES}
    curve: list[list[float]] = [[] for _ in range(cfg.sessions)]
    with tempfile.TemporaryDirectory() as tmp:
        for r in range(cfg.repeats):
            store = MemoryStore(Path(tmp) / f"repeat-{r}")
            for k, item in enumerate(curriculum(cfg, r)):
                with_mem = _session(cfg, item, True, store)
                with_mem.run_to_end()
                style = with_mem.engine.accounts[pid].meta.get("style", "default")
                styles[item["regime"]][style] += 1
                without = _session(cfg, item, False, None)
                without.run_to_end()
                a = flat(scorecard(with_mem, pid))
                b = flat(scorecard(without, pid))
                pairs.append(
                    {
                        "repeat": r,
                        "index": k,
                        **item,
                        "style": style,
                        "memory": {m: a.get(m, 0.0) for m in METRICS},
                        "stateless": {m: b.get(m, 0.0) for m in METRICS},
                    }
                )
                curve[k].append(a.get("pnl", 0.0) - b.get("pnl", 0.0))
                done += 1
                say(done / total, f"Sequence {r + 1}/{cfg.repeats}: session {k + 1}")
    diff = {m: _paired([p["memory"][m] - p["stateless"][m] for p in pairs], rng) for m in METRICS}
    means = {
        arm: {m: round(statistics.mean(p[arm][m] for p in pairs), 4) for m in METRICS}
        for arm in ("memory", "stateless")
    }
    half = max(1, cfg.sessions // 4)
    early = [p for p in pairs if p["index"] < half]
    late = [p for p in pairs if p["index"] >= cfg.sessions - half]
    phases = {
        name: _paired([p["memory"]["pnl"] - p["stateless"]["pnl"] for p in group], rng)
        for name, group in (("first_quarter", early), ("last_quarter", late))
    }
    by_regime = {
        reg: _paired(
            [p["memory"]["pnl"] - p["stateless"]["pnl"] for p in pairs if p["regime"] == reg], rng
        )
        for reg in REGIMES
    }
    cum: list[float] = []
    running = 0.0
    for vals in curve:
        running += statistics.mean(vals) if vals else 0.0
        cum.append(round(running, 3))
    return {
        "kind": "memory",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "config": asdict(cfg),
        "agent_label": "AI market maker" if cfg.agent == "market_maker" else "Agent B",
        "provider": "mock",
        "metrics": list(METRICS),
        "labels": LABELS,
        "means": means,
        "difference": diff,
        "phases": phases,
        "by_regime": by_regime,
        "cumulative_pnl_gap": cum,
        "styles": {r: dict(c) for r, c in styles.items()},
        "verdict": verdict(diff) + detail_verdict(by_regime, phases),
        "sessions": pairs,
        "notes": [
            "Paired comparison: each session is played twice on the same seed, once with memory "
            "and once without, so luck in the draw cancels out.",
            "Memory starts empty in every sequence. Differences show what memory changed.",
            "The mock agent uses memory like a simple learner: it tries each of four trading "
            "styles once per regime, then sticks with the best average P&L. A real model gets the "
            "same memory as text in its prompt and decides for itself.",
            "Intervals are bootstrap 95% intervals of the mean paired difference; a finding is "
            "only stated when its interval excludes zero.",
        ],
    }


def save_memory_lab(results: dict, lab_dir: Path = LAB_DIR) -> Path:
    """Write the results and mark them as the latest."""
    lab_dir.mkdir(parents=True, exist_ok=True)
    path = lab_dir / f"memory-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=1))
    (lab_dir / "memory_latest.json").write_text(json.dumps(results, indent=1))
    return path
