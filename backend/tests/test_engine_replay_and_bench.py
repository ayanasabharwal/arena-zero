"""Engine-level replay of a large random stream, the CLI simulation and the benchmark."""

from __future__ import annotations

import time

import pytest

from app.cli import main as cli_main
from app.cli import random_order_flow
from app.engine.matching import MatchingEngine, check_invariants
from app.engine.models import EngineConfig
from app.engine.replay import replay, verify_replay


def test_replay_reproduces_book_and_pnl():
    eng = MatchingEngine(EngineConfig())
    random_order_flow(eng, 3000, 10, seed=7)
    again = replay(eng.log.all(), eng.config)
    assert again.market_snapshot(10) == eng.market_snapshot(10)
    mark = eng.mark_price()
    for pid, acct in eng.accounts.items():
        other = again.accounts[pid]
        assert (other.cash, other.position, other.realised, other.total_pnl(mark)) == (
            acct.cash,
            acct.position,
            acct.realised,
            acct.total_pnl(mark),
        )
    assert verify_replay(eng.log.all(), eng.config).ok


def test_cli_simulate_10k(capsys):
    assert cli_main(["simulate", "--orders", "10000"]) == 0
    out = capsys.readouterr().out
    assert "Invariants: ALL HOLD" in out


@pytest.mark.slow
def test_benchmark_at_least_5000_orders_per_second():
    eng = MatchingEngine(EngineConfig())
    n = 30_000
    started = time.perf_counter()
    random_order_flow(eng, n, 50, seed=3)
    rate = n / (time.perf_counter() - started)
    assert check_invariants(eng) == []
    print(f"\nengine throughput: {rate:,.0f} actions/s")
    assert rate >= 5000
