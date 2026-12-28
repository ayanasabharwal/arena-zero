"""Bots: each runs 1,000 ticks without exceptions and is deterministic for a fixed seed."""

from __future__ import annotations

import pytest

from app.bots import BOT_TYPES
from app.engine.events import Event
from app.engine.matching import check_invariants
from app.engine.session import BotSpec, Session, SessionConfig, SessionError


def bot_session(bot_type: str, seed: int, regime: str = "normal") -> Session:
    bots = [BotSpec("liquidity", 1), BotSpec("noise", 1)]
    if bot_type not in ("liquidity", "noise"):
        bots.append(BotSpec(bot_type, 1))
    return Session(SessionConfig(duration_s=100, regime=regime, bots=bots, seed=seed))


@pytest.mark.parametrize("bot_type", sorted(BOT_TYPES))
def test_each_bot_runs_1000_ticks(bot_type):
    session = bot_session(bot_type, seed=11, regime="volatile")
    session.run_to_end()
    assert session.tick == 1000
    assert check_invariants(session.engine) == []
    pid = f"{bot_type}-1"
    assert session.engine.accounts[pid].orders_submitted > 0, f"{bot_type} never traded"


def behaviour(events: list[Event]) -> list[tuple]:
    """The log with random identifiers (order uuids, session id) replaced by stable labels."""
    labels: dict[str, str] = {}

    def norm(value: object) -> object:
        if isinstance(value, dict):
            return {k: norm(v) for k, v in value.items() if k != "session_id"}
        if isinstance(value, list):
            return [norm(v) for v in value]
        if isinstance(value, str) and len(value) == 36 and value.count("-") == 4:
            return labels.setdefault(value, f"order#{len(labels) + 1}")
        return value

    return [(e.seq, e.ts_ms, e.type, norm(e.payload)) for e in events]


@pytest.mark.parametrize("bot_type", sorted(BOT_TYPES))
def test_bots_are_deterministic(bot_type):
    a, b = bot_session(bot_type, seed=5), bot_session(bot_type, seed=5)
    a.run_to_end()
    b.run_to_end()
    assert behaviour(a.engine.log.all()) == behaviour(b.engine.log.all())


def test_different_seeds_differ():
    a, b = bot_session("noise", seed=1), bot_session("noise", seed=2)
    a.run_to_end()
    b.run_to_end()
    assert behaviour(a.engine.log.all()) != behaviour(b.engine.log.all())


def test_liquidity_provider_keeps_book_two_sided():
    session = bot_session("momentum", seed=3)
    session.start()
    one_sided = 0
    for _ in range(500):
        session.step()
        book = session.engine.book
        if book.best_bid() is None or book.best_ask() is None:
            one_sided += 1
    assert one_sided <= 5


def test_session_requires_a_liquidity_provider():
    with pytest.raises(SessionError):
        Session(SessionConfig(bots=[BotSpec("noise", 2)]))


def test_unknown_bot_type_rejected():
    with pytest.raises(SessionError):
        Session(SessionConfig(bots=[BotSpec("liquidity", 1), BotSpec("not_a_bot", 1)]))
