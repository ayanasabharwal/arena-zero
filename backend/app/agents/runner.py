"""One agent turn: read context under the lock, think without it, act under the lock again."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

from app.agents.base import LLMAgent

if TYPE_CHECKING:
    from app.engine.session import Session


async def agent_turn(session: Session, agent: LLMAgent, lock: asyncio.Lock | None = None) -> None:
    """Run one decision for ``agent``. The model call happens outside the session lock, so a slow
    model never stalls the market; orders are applied at the session time they arrive."""
    guard = lock if lock is not None else contextlib.nullcontext()
    agent.in_flight = True
    try:
        async with guard:
            agent.next_decision_ms = session.clock_ms + agent.interval_ms
            market, account = session.agent_inputs(agent)
            clock, remaining = session.clock_ms, max(0, session.duration_ms - session.clock_ms)
        plan = await agent.decide(market, account, clock, remaining)
        async with guard:
            session.apply_agent_plan(agent, plan)
    finally:
        agent.in_flight = False
