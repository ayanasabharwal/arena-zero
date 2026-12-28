"""Soak test: one long, busy session with every kind of participant, checked live.

The session runs at full speed (simulated time), so 30 market minutes take seconds. Every 10
simulated seconds it checks the exchange invariants (positions and cash sum to zero, book not
crossed, open-order exposure in sync, P&L identity). It records how long each tick takes, how big
the event log gets and how much memory Python holds, and at the end it replays the whole log and
checks the replay matches the original event by event.
"""

from __future__ import annotations

import asyncio
import statistics
import time
import tracemalloc

from app.agents.runner import agent_turn
from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig

MIX = [
    BotSpec("liquidity", 2),
    BotSpec("fast_maker", 1),
    BotSpec("noise", 4),
    BotSpec("momentum", 2),
    BotSpec("meanrev", 1),
    BotSpec("book_reader", 1),
    BotSpec("whale", 1),
    BotSpec("value", 1),
    BotSpec("spoofer", 1),
    BotSpec("layerer", 1),
    BotSpec("wash", 1, {"team": "wash", "role": "a"}),
    BotSpec("wash", 1, {"team": "wash", "role": "b"}),
]


def soak_config(
    minutes: float = 30.0, seed: int = 5, scenario: str = "news_shock"
) -> SessionConfig:
    """The soak market: up to 30 minutes, heavy flow, cheaters, both AI agents."""
    return SessionConfig(
        name="Soak test",
        duration_s=int(minutes * 60),
        regime="volatile",
        bots=list(MIX),
        llm_agents=[AgentSpec("market_maker", "fast"), AgentSpec("directional", "fast")],
        seed=seed,
        scenario=scenario,
    )


def run_soak(minutes: float = 30.0, seed: int = 5, check_every_s: int = 10, progress=None) -> dict:
    """Run the soak and return a report (``ok`` is True only if every check passed)."""
    say = progress or (lambda _f, _m: None)
    session = Session(soak_config(minutes, seed))
    tracemalloc.start()
    started = time.perf_counter()
    tick_ms: list[float] = []
    violations: list[dict] = []
    checks = 0
    every = max(1, check_every_s * 1000 // session.config.tick_ms)
    mem_samples: list[tuple[float, int]] = []

    async def go() -> None:
        nonlocal checks
        session.start()
        while True:
            t0 = time.perf_counter()
            alive = session.step()
            if alive:
                for agent in session.due_agents():
                    await agent_turn(session, agent)
            tick_ms.append((time.perf_counter() - t0) * 1000)
            if session.tick % every == 0 or not alive:
                checks += 1
                for problem in check_invariants(session.engine):
                    violations.append({"t": session.clock_ms / 1000, "problem": problem})
                current, _peak = tracemalloc.get_traced_memory()
                mem_samples.append((session.clock_ms / 1000, current))
                say(session.clock_ms / session.duration_ms, f"{session.clock_ms // 1000}s")
            if not alive:
                break

    asyncio.run(go())
    wall = time.perf_counter() - started
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    replay = verify_replay(session.engine.log.all())
    ticks = sorted(tick_ms)
    events = len(session.engine.log)
    first_mem = mem_samples[len(mem_samples) // 10][1] if mem_samples else 0
    last_mem = mem_samples[-1][1] if mem_samples else 0
    return {
        "ok": not violations and replay.ok,
        "sim_minutes": minutes,
        "wall_s": round(wall, 2),
        "speedup": round(minutes * 60 / wall, 1) if wall else None,
        "ticks": len(ticks),
        "tick_ms": {
            "p50": round(statistics.median(ticks), 3),
            "p99": round(ticks[int(0.99 * (len(ticks) - 1))], 3),
            "max": round(ticks[-1], 3),
        },
        "events": events,
        "trades": session.engine.market_snapshot(1)["trade_count"],
        "participants": len(session.engine.accounts),
        "alerts": len(session.surveillance.alerts),
        "killed": sorted(session.engine.killed),
        "agent_decisions": sum(a.stats["decisions"] for a in session.agents),
        "model_call_records": len(session.model_calls),
        "invariant_checks": checks,
        "violations": violations[:20],
        "replay_ok": replay.ok,
        "replay_detail": replay.detail if not replay.ok else None,
        "python_memory_mb": {
            "peak": round(peak / 1e6, 1),
            "at_10pct": round(first_mem / 1e6, 1),
            "at_end": round(last_mem / 1e6, 1),
        },
        "memory_per_1k_events_kb": round(
            (last_mem - first_mem) / max(1, events * 0.9) * 1000 / 1e3, 1
        ),
    }
