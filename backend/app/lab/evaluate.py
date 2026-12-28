"""Stress-test evaluation: one agent, every scenario, many seeds, one report.

The agent under test joins a standard honest market. In every run the rule-based market maker
(``liquidity-1``) is scored too, on the same market, as a baseline. Results are averaged per
scenario with bootstrap 95% intervals, so one lucky run can't carry the report.
"""

from __future__ import annotations

import json
import random
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.agents.llm_client import AgentConfig
from app.bots import BOT_TYPES
from app.engine.scenarios import SCENARIOS
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.scorecard import flat, scorecard
from app.surveillance.adaptive import LAB_DIR

POPULATION: tuple[tuple[str, int], ...] = (
    ("liquidity", 2),
    ("noise", 3),
    ("momentum", 1),
    ("meanrev", 1),
    ("book_reader", 1),
)
BASELINE_PID = "liquidity-1"
HEADLINE = (
    "pnl",
    "max_drawdown",
    "spread_capture",
    "adverse_selection",
    "peak_inventory",
    "alerts_critical",
    "killed",
)


@dataclass
class EvalConfig:
    """What to test and how hard. ``target`` is {"kind": "bot"|"llm"|"sdk", ...}."""

    target: dict = field(default_factory=lambda: {"kind": "llm", "type": "market_maker"})
    scenarios: list[str] = field(default_factory=lambda: list(SCENARIOS))
    seeds: int = 4
    duration_s: int = 120
    seed: int = 11
    use_real_model: bool = False  # LLM targets run in mock mode unless this is set

    def validate(self) -> str | None:
        """Return a problem, or None."""
        kind = self.target.get("kind")
        if kind == "bot" and self.target.get("type") not in BOT_TYPES:
            return "unknown bot type"
        if kind == "llm" and self.target.get("type", "market_maker") != "market_maker":
            return "the only built-in AI agent is the market maker"
        if kind == "sdk" and not self.target.get("path"):
            return "an SDK agent needs a path"
        if kind not in ("bot", "llm", "sdk"):
            return "target kind must be bot, llm or sdk"
        bad = [s for s in self.scenarios if s not in SCENARIOS]
        if bad or not self.scenarios:
            return f"unknown scenario(s): {', '.join(bad) or 'none chosen'}"
        if not 1 <= self.seeds <= 30:
            return "seeds must be 1-30"
        if not 30 <= self.duration_s <= 600:
            return "duration_s must be 30-600"
        return None


def target_label(target: dict) -> str:
    """Human-readable name of the agent under test."""
    if target["kind"] == "bot":
        return BOT_TYPES[target["type"]].info.label
    if target["kind"] == "llm":
        return f"AI market maker ({target.get('tier', 'fast')})"
    return Path(target["path"]).stem


def build_session(
    cfg: EvalConfig, scenario: str, seed: int, agent_config: AgentConfig
) -> tuple[Session, str]:
    """The market for one run, and the participant id of the agent under test."""
    bots = [BotSpec(t, n) for t, n in POPULATION]
    llm: list[AgentSpec] = []
    t = cfg.target
    if t["kind"] == "bot":
        bots.append(BotSpec(t["type"], 1, dict(t.get("params", {}))))
    elif t["kind"] == "llm":
        llm.append(AgentSpec("market_maker", t.get("tier", "fast")))
    config = SessionConfig(
        name=f"Evaluation {scenario} {seed}",
        duration_s=cfg.duration_s,
        bots=bots,
        llm_agents=llm,
        seed=seed,
        scenario=scenario,
    )
    session = Session(config, agent_config=agent_config)
    if t["kind"] == "bot":
        n = sum(1 for b in config.bots if b.type == t["type"])
        pid = f"{t['type']}-{n}"
    elif t["kind"] == "llm":
        pid = "ai-market-maker-1"
    else:
        from arenazero_sdk.harness import attach_sdk_agent

        pid = attach_sdk_agent(session, t["path"], t.get("name", "SDK agent"))
    return session, pid


def _ci(values: list[float], rng: random.Random) -> list[float] | None:
    if len(values) < 2:
        return None
    means = []
    for _ in range(300):
        sample = [values[rng.randrange(len(values))] for _ in values]
        means.append(sum(sample) / len(sample))
    means.sort()
    return [round(means[int(0.025 * len(means))], 4), round(means[int(0.975 * len(means)) - 1], 4)]


def summarise(rows: list[dict[str, float]], rng: random.Random) -> dict:
    """Mean, 95% interval and n per metric."""
    keys = sorted({k for r in rows for k in r})
    out = {}
    for k in keys:
        vals = [r[k] for r in rows if k in r]
        out[k] = {
            "mean": round(statistics.mean(vals), 4) if vals else None,
            "ci": _ci(vals, rng),
            "n": len(vals),
        }
    return out


def run_evaluation(
    cfg: EvalConfig,
    progress: Callable[[float, str], None] | None = None,
    agent_config: AgentConfig | None = None,
) -> dict:
    """Run every scenario and seed and return the report."""
    problem = cfg.validate()
    if problem:
        raise ValueError(problem)
    say = progress or (lambda _f, _m: None)
    if agent_config is None or not cfg.use_real_model:
        agent_config = AgentConfig()  # mock provider: free and deterministic
    started = time.time()
    rng = random.Random(cfg.seed)
    total = len(cfg.scenarios) * cfg.seeds
    done = 0
    per_scenario = {}
    example_cards: dict[str, dict] = {}
    for scenario in cfg.scenarios:
        target_rows: list[dict[str, float]] = []
        base_rows: list[dict[str, float]] = []
        for i in range(cfg.seeds):
            seed = cfg.seed * 1000 + i
            session, pid = build_session(cfg, scenario, seed, agent_config)
            session.run_to_end()
            card = scorecard(session, pid)
            target_rows.append(flat(card))
            base_rows.append(flat(scorecard(session, BASELINE_PID)))
            if i == 0:
                example_cards[scenario] = card
            done += 1
            say(done / total, f"{SCENARIOS[scenario].label}: run {i + 1}/{cfg.seeds}")
        per_scenario[scenario] = {
            "label": SCENARIOS[scenario].label,
            "tests": SCENARIOS[scenario].tests,
            "target": summarise(target_rows, rng),
            "baseline": summarise(base_rows, rng),
        }
    return {
        "kind": "evaluation",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "config": asdict(cfg),
        "target_label": target_label(cfg.target),
        "baseline_label": "Rule-based market maker (same markets)",
        "provider": agent_config.provider,
        "scenarios": per_scenario,
        "headline": list(HEADLINE),
        "example_cards": example_cards,
        "notes": [
            "Every scenario runs on the same seeds, so differences between scenarios come from "
            "the scenario, not from luck in the draw.",
            "The baseline is the rule-based market maker in the very same markets.",
            "Intervals are bootstrap 95% intervals of the mean over seeds; with few seeds they "
            "are wide and should be read as rough.",
            "AI agents run with the mock provider unless 'use real model' is set; the mock agent "
            "is scripted, so 'adversarial instructions' only tests something with a real model.",
        ],
    }


def save_evaluation(results: dict, lab_dir: Path = LAB_DIR) -> Path:
    """Write the report and mark it as the latest."""
    lab_dir.mkdir(parents=True, exist_ok=True)
    path = lab_dir / f"evaluation-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=1))
    (lab_dir / "evaluation_latest.json").write_text(json.dumps(results, indent=1))
    return path
