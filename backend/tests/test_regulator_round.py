"""Regulator rounds (hidden alerts, random cheater start) and the end-of-round summary."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.engine.models import OrderType, Side
from app.engine.session import BotSpec, Session, SessionConfig
from app.main import app, manager
from app.summary import player_summary

BODY = {
    "name": "Regulator round",
    "duration_s": 120,
    "seed": 4,
    "bots": [
        {"type": "liquidity", "count": 2},
        {"type": "noise", "count": 2},
        {"type": "spoofer", "count": 1, "params": {"warmup_ticks": 20}},
    ],
    "regulator_mode": True,
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def test_cheater_start_is_randomised_in_regulator_rounds():
    def warmup(regulator: bool, seed: int) -> int:
        s = Session(
            SessionConfig(
                name="r",
                bots=[BotSpec("liquidity", 1), BotSpec("spoofer", 1)],
                seed=seed,
                regulator_mode=regulator,
            )
        )
        spoofer = next(b for b in s.bots if b.participant_id.startswith("spoofer"))
        return int(spoofer.params["warmup_ticks"])

    assert warmup(False, 1) == 50  # the bot's own default
    starts = {warmup(True, seed) for seed in range(1, 8)}
    assert all(150 <= x <= 1100 for x in starts) and len(starts) > 3


def test_alerts_hidden_until_the_regulator_flags(client):
    res = client.post("/sessions", json=BODY).json()
    sid, admin = res["session_id"], {"Authorization": f"Bearer {res['admin_token']}"}
    reg = client.post(f"/sessions/{sid}/join", json={"display_name": "Reg", "role": "regulator"})
    reg_auth = {"Authorization": f"Bearer {reg.json()['token']}"}
    client.post(f"/sessions/{sid}/start", headers=admin)
    # Wait until surveillance has really raised something.
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if manager.get(sid).session.surveillance.alerts:
            break
        time.sleep(0.3)
    assert manager.get(sid).session.surveillance.alerts, "surveillance ran underneath"
    assert client.get(f"/sessions/{sid}/alerts").json() == []
    board = client.get(f"/sessions/{sid}/leaderboard").json()
    assert all(r["alerts"] == 0 and not r["kill_switched"] for r in board)
    assert client.get(f"/sessions/{sid}/snapshot").json()["session"]["surveillance_hidden"]
    live = manager.get(sid).session
    assert not live.surveillance.enforce, "no kill switch before the regulator's call"
    assert not live.engine.killed
    # The regulator makes a call; now the computer's alerts appear.
    suspect = next(r for r in board if r["kind"] == "bot")["participant_id"]
    assert (
        client.post(
            f"/sessions/{sid}/flags", json={"suspect_id": suspect, "reason": "x"}, headers=reg_auth
        ).status_code
        == 201
    )
    assert client.get(f"/sessions/{sid}/alerts").json()
    assert not client.get(f"/sessions/{sid}/snapshot").json()["session"]["surveillance_hidden"]
    assert live.surveillance.enforce, "after the call, surveillance enforces again"


def test_player_summary_has_profit_rank_trades_cheater_and_tip():
    s = Session(
        SessionConfig(
            name="t",
            duration_s=40,
            bots=[BotSpec("liquidity", 2), BotSpec("noise", 2), BotSpec("spoofer", 1)],
            seed=3,
        )
    )
    pid = s.join_human("Ayana").participant_id
    s.start()
    for i in range(400):
        s.step()
        if i in (50, 150):
            s.submit(pid, Side.BUY, OrderType.MARKET, 10)
        if i in (100, 250):
            s.submit(pid, Side.SELL, OrderType.MARKET, 10)
    while s.step():
        pass
    out = player_summary(s, pid)
    assert out["me"]["rank"] >= 1 and out["me"]["of"] >= 5
    assert out["best_trade"] is not None and out["trades"] >= 2
    assert out["cheaters"] and out["cheaters"][0]["attack"] == "spoofing"
    assert "market orders" in out["tip"]
    assert pid in s.report()["summaries"]
