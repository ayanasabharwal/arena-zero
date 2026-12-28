"""Sessions: lifecycle, human participation, full-session replay and the CLI run command."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from app.cli import main as cli_main
from app.engine.events import EventType
from app.engine.matching import check_invariants
from app.engine.models import OrderType, RejectReason, Side
from app.engine.replay import replay, verify_replay
from app.engine.session import Session, SessionError, preset_config


def test_lifecycle_and_state_errors():
    s = Session(preset_config("demo", seed=1, duration_s=60))
    with pytest.raises(SessionError):
        s.pause()
    s.start()
    with pytest.raises(SessionError):
        s.start()
    for _ in range(10):
        s.step()
    s.pause()
    human = s.join_human("Ayana")
    res = s.submit(human.participant_id, Side.BUY, OrderType.MARKET, 1)
    assert res.reject_reason is RejectReason.SESSION_NOT_RUNNING
    assert not s.step(), "paused sessions do not tick"
    s.start()
    s.end()
    assert s.status == "ended"
    states = [e.payload["state"] for e in s.engine.log.all() if e.type is EventType.SESSION_STATE]
    assert states == ["created", "running", "paused", "running", "ended"]


def test_session_ends_at_duration():
    s = Session(preset_config("calm", seed=2, duration_s=60))
    s.run_to_end()
    assert s.status == "ended" and s.clock_ms == 60_000 and s.tick == 600
    assert s.end_reason == "duration reached"


def test_human_trades_through_the_same_engine():
    s = Session(preset_config("demo", seed=4, duration_s=60))
    s.start()
    for _ in range(20):
        s.step()
    human = s.join_human("Ayana")
    res = s.submit(human.participant_id, Side.BUY, OrderType.MARKET, 10)
    assert res.accepted and res.trades
    assert s.engine.accounts[human.participant_id].position == sum(t.qty for t in res.trades)
    rows = {r["participant_id"]: r for r in s.leaderboard()}
    assert rows[human.participant_id]["kind"] == "human"
    assert "news" not in rows, "the hidden news participant is not on the leaderboard"
    assert check_invariants(s.engine) == []


def test_full_session_replay_is_exact():
    s = Session(preset_config("chaos", seed=3, duration_s=120))
    s.start()
    human = s.join_human("Tester")
    for i in range(1200):
        if not s.step():
            break
        if i % 50 == 0:
            s.submit(human.participant_id, Side.BUY if i % 100 else Side.SELL, OrderType.MARKET, 5)
    s.end()
    events = s.engine.log.all()
    check = verify_replay(events)
    assert check.ok, check.detail
    again = replay(events)
    assert again.market_snapshot(10) == s.engine.market_snapshot(10)
    mark = s.engine.mark_price()
    for pid, acct in s.engine.accounts.items():
        assert again.accounts[pid].total_pnl(mark) == acct.total_pnl(mark)
        assert again.accounts[pid].cash == acct.cash
    assert again.killed == s.engine.killed


def test_candles_are_continuous():
    s = Session(preset_config("calm", seed=1, duration_s=60))
    s.run_to_end()
    seconds = [c.t for c in s.market_data.candles]
    assert seconds == list(range(seconds[0], seconds[-1] + 1))
    assert all(c.low <= min(c.o, c.c) and c.h >= max(c.o, c.c) for c in s.market_data.candles)


def test_cli_run_demo(capsys):
    assert cli_main(["run", "--preset", "demo", "--seed", "1"]) == 0
    out = capsys.readouterr().out
    assert "Trade tape" in out and "Leaderboard" in out
    assert "KILL-SWITCHED" in out and "spoofing" in out
    assert "Replay: OK" in out and "Invariants: ALL HOLD" in out


def test_same_seed_same_output_across_processes():
    """Seeded runs must not depend on Python's per-process hash randomisation."""
    outputs = []
    for hash_seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        proc = subprocess.run(
            [sys.executable, "-m", "app.cli", "run", "--preset", "demo", "--seed", "3"],
            capture_output=True,
            text=True,
            env=env,
            check=True,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        )
        outputs.append([ln for ln in proc.stdout.splitlines() if "simulated in" not in ln])
    assert outputs[0] == outputs[1]
