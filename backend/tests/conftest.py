"""Shared fixtures and helpers for engine tests."""

from __future__ import annotations

import os

import pytest

# API tests create many sessions; keep the cap out of the way (one test checks it explicitly).
os.environ.setdefault("MAX_CONCURRENT_SESSIONS", "50")
os.environ.setdefault("SESSION_TOKEN_SECRET", "test-secret")

from app.engine.matching import MatchingEngine, OrderResult
from app.engine.models import EngineConfig, OrderType, ParticipantKind, Side


class Desk:
    """Tiny helper that keeps engine tests short and readable."""

    def __init__(self, engine: MatchingEngine) -> None:
        self.engine = engine
        self.ts = 0

    def tick(self, ms: int = 10) -> int:
        """Advance the test clock."""
        self.ts += ms
        return self.ts

    def limit(self, pid: str, side: str, price: float, qty: int) -> OrderResult:
        """Submit a limit order at a display price."""
        return self.engine.submit_order(
            pid, Side(side), OrderType.LIMIT, qty, round(price * 100), self.tick()
        )

    def market(self, pid: str, side: str, qty: int) -> OrderResult:
        """Submit a market order."""
        return self.engine.submit_order(pid, Side(side), OrderType.MARKET, qty, None, self.tick())


@pytest.fixture
def engine() -> MatchingEngine:
    """A running engine with participants A, B, C (kind BOT, so 20 orders/s)."""
    eng = MatchingEngine(EngineConfig())
    for pid in ("A", "B", "C"):
        eng.add_participant(pid, pid, ParticipantKind.BOT, 0)
    eng.set_state("running", 0)
    return eng


@pytest.fixture
def desk(engine: MatchingEngine) -> Desk:
    """Order-entry helper bound to the ``engine`` fixture."""
    return Desk(engine)


@pytest.fixture(autouse=True)
def _isolated_league(tmp_path, monkeypatch):
    """Keep test runs out of the real Arena league file."""
    import app.arena as arena

    monkeypatch.setattr(arena, "LEAGUE_PATH", tmp_path / "league.json")


@pytest.fixture(autouse=True)
def _isolated_data(tmp_path, monkeypatch):
    """Keep saved sessions, agent memory and accounts in a temp folder during tests."""
    import app.accounts as accounts
    import app.agents.memory as memory
    import app.archive as archive

    monkeypatch.setattr(archive, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(memory, "MEMORY_DIR", tmp_path / "memory")
    monkeypatch.setattr(accounts, "ACCOUNTS_DIR", tmp_path / "accounts")
    monkeypatch.setattr(accounts, "ITERATIONS", 1000)
