"""Test your own AI agent: one market, the user's strategy, the real model, a full report card.

The user writes a strategy in plain English. It becomes the objective of an AI trader (see
``app.agents.custom_agent``), which trades one honest market against the standard bot population.
The result is the same report card every other agent gets, plus what surveillance flagged, whether
the exchange rejected or kill-switched it, and what the agent said it was doing. No user code runs
on the server: only the model, with the user's text in its prompt.
"""

from __future__ import annotations

import random
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from app.agents.custom_agent import clean_strategy
from app.agents.llm_client import AgentConfig
from app.engine.events import EventType
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.evaluate import POPULATION
from app.lab.scorecard import scorecard

AGENT_PID = "ai-custom-1"


@dataclass
class CustomConfig:
    """One test run."""

    strategy: str
    regime: str = "normal"
    duration_s: int = 120
    seed: int | None = None
    use_real_model: bool = True


def build(cfg: CustomConfig, seed: int, agent_config: AgentConfig) -> Session:
    """An honest market with the user's agent in it."""
    config = SessionConfig(
        name="Your agent test",
        duration_s=cfg.duration_s,
        regime=cfg.regime,
        bots=[BotSpec(t, n) for t, n in POPULATION],
        llm_agents=[AgentSpec("custom", "fast", strategy=clean_strategy(cfg.strategy))],
        seed=seed,
    )
    return Session(config, agent_config=agent_config)


def run_custom(
    cfg: CustomConfig,
    progress: Callable[[float, str], None] | None = None,
    agent_config: AgentConfig | None = None,
) -> dict:
    """Run the market and collect everything the results page shows."""
    say = progress or (lambda _f, _m: None)
    if agent_config is None or not cfg.use_real_model:
        agent_config = AgentConfig()
    seed = cfg.seed if cfg.seed is not None else random.randint(1, 2**31 - 1)
    started = time.time()
    say(0.02, "Building the market")
    session = build(cfg, seed, agent_config)
    agent = session.agents[0]
    say(0.05, f"Trading {cfg.duration_s // 60} min of market with {agent.model}")
    total_ms = max(1, session.duration_ms)

    def tick(s: Session) -> None:
        a = s.agents[0]
        say(
            0.05 + 0.88 * min(1.0, s.clock_ms / total_ms),
            f"{s.clock_ms // 1000}s of {total_ms // 1000}s · decision {a.stats['decisions']}",
        )

    session.run_to_end(tick)
    say(0.95, "Scoring")
    pid = AGENT_PID
    rejects: Counter = Counter()
    for ev in session.engine.log.since(0):
        if ev.type == EventType.ORDER_REJECTED and ev.payload.get("participant_id") == pid:
            rejects[str(ev.payload.get("reason"))] += 1
    alerts = [
        {
            "t": round(a.ts_ms / 1000, 1),
            "rule": a.rule.value,
            "severity": a.severity.value,
            "explanation": a.explanation,
        }
        for a in session.surveillance.alerts
        if a.participant_id == pid
    ]
    decisions = [
        {
            "t": round(d["ts_ms"] / 1000, 1),
            "mode": d["mode"],
            "text": d["rationale"],
            "calls": [
                {"tool": c["name"], "args": c.get("args", {}), "status": c["result"].get("status")}
                for c in d["tool_calls"]
                if not c.get("context")
            ],
        }
        for d in list(agent.history)
        if not d["skipped"]
    ]
    return {
        "kind": "custom",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "strategy": agent.strategy,
        "regime": cfg.regime,
        "duration_s": cfg.duration_s,
        "seed": seed,
        "provider": agent_config.provider,
        "model": agent.model,
        "scorecard": scorecard(session, pid),
        "rejects": dict(rejects),
        "alerts": alerts,
        "killed": pid in session.engine.killed,
        "stats": dict(agent.stats),
        "decisions": decisions[-12:],
        "notes": [
            "One market against the standard bots (market makers, noise, momentum, "
            "mean-reversion, book reader). Run it again for a different market.",
            "Rejected orders are the exchange's limits holding; alerts are surveillance noticing.",
        ]
        + (
            [
                "Mock model: it cannot read your strategy, so this is Agent B's standard script. "
                "The server has no real model configured."
            ]
            if agent_config.provider == "mock"
            else []
        ),
    }
