"""Bots stay anonymous while a round is live and are revealed when it ends."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.api.mask import Mask
from app.engine.session import BotSpec, Session, SessionConfig
from app.main import app, manager

DEMO = {
    "name": "Mask test",
    "duration_s": 60,
    "regime": "normal",
    "seed": 1,
    "bots": [
        {"type": "liquidity", "count": 2},
        {"type": "noise", "count": 3},
        {"type": "spoofer", "count": 1},
    ],
}
SECRETS = (
    "Spoofer",
    "spoofer-",
    "Noise trader",
    "noise-",
    "Liquidity provider",
    "liquidity-",
    "bot_type",
)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def leaks(obj) -> list[str]:
    text = json.dumps(obj)
    return [s for s in SECRETS if s in text]


def test_mask_aliases_ids_names_and_drops_types():
    s = Session(
        SessionConfig(
            name="m",
            duration_s=60,
            bots=[BotSpec("liquidity", 1), BotSpec("spoofer", 1), BotSpec("noise", 1)],
        )
    )
    m = Mask.build(s)
    rows = m.apply(s.leaderboard())
    assert {r["display_name"] for r in rows} == {"Trader A", "Trader B", "Trader C"}
    assert all("bot_type" not in r and r["participant_id"].startswith("trader-") for r in rows)
    assert "Spoofer" not in m.text("Spoofer 1 cancelled an order")
    real = next(k for k in m.ids if k.startswith("spoofer"))
    assert m.real_id(m.ids[real]) == real


def test_live_payloads_hide_bots_until_the_end(client):
    res = client.post("/sessions", json=DEMO)
    sid, admin = res.json()["session_id"], {"Authorization": f"Bearer {res.json()['admin_token']}"}
    client.post(f"/sessions/{sid}/start", headers=admin)
    # Let the spoofer act and surveillance react.
    deadline = time.monotonic() + 20
    alerts = []
    while time.monotonic() < deadline and not alerts:
        alerts = client.get(f"/sessions/{sid}/alerts").json()
        time.sleep(0.3)
    for path in ("snapshot", "leaderboard", "alerts", "agents", "report"):
        body = client.get(f"/sessions/{sid}/{path}").json()
        if path == "snapshot":
            body = {k: v for k, v in body.items() if k != "config"}  # counts only
        if path == "report":
            body = {k: v for k, v in body.items() if k != "config"}
        assert not leaks(body), (path, leaks(body))
    with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
        got = 0
        for _ in range(40):
            msg = ws.receive_json()
            if msg["type"] in ("leaderboard", "alert"):
                assert not leaks(msg), msg["type"]
                got += 1
            if got >= 2:
                break
    # Scorecards accept the alias id a browser holds.
    alias = client.get(f"/sessions/{sid}/leaderboard").json()[0]["participant_id"]
    assert client.get(f"/sessions/{sid}/scorecard/{alias}").status_code == 200
    # After the end the real identities come back.
    client.post(f"/sessions/{sid}/end", headers=admin)
    names = {r["display_name"] for r in client.get(f"/sessions/{sid}/leaderboard").json()}
    assert any(n.startswith("Spoofer") for n in names)
