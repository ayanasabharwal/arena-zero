"""API: REST lifecycle, orders, auth, caps and the WebSocket stream (httpx TestClient)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.main import app, manager

DEMO = {
    "name": "API test",
    "duration_s": 60,
    "regime": "normal",
    "seed": 1,
    "bots": [
        {"type": "liquidity", "count": 2},
        {"type": "noise", "count": 3},
        {"type": "spoofer", "count": 1},
    ],
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def create(client: TestClient, body: dict | None = None) -> tuple[str, dict]:
    res = client.post("/sessions", json=body or DEMO)
    assert res.status_code == 201, res.text
    data = res.json()
    return data["session_id"], {"Authorization": f"Bearer {data['admin_token']}"}


def join(client: TestClient, sid: str, name: str = "Ayana") -> tuple[str, dict]:
    res = client.post(f"/sessions/{sid}/join", json={"display_name": name})
    assert res.status_code == 200
    data = res.json()
    return data["participant_id"], {"Authorization": f"Bearer {data['token']}"}


def wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_health_and_presets(client):
    assert client.get("/health").json()["status"] == "ok"
    presets = {p["id"]: p for p in client.get("/presets").json()}
    assert presets["demo"]["label"] == "Demo: catch the spoofer"


def test_full_flow_create_join_start_order_snapshot_end_report(client):
    sid, admin = create(client)
    pid, me = join(client, sid)
    # Orders before start are rejected by the engine with a readable reason.
    early = client.post(
        f"/sessions/{sid}/orders", json={"side": "BUY", "type": "MARKET", "qty": 1}, headers=me
    )
    assert early.json()["reject_reason"] == "SESSION_NOT_RUNNING"

    assert client.post(f"/sessions/{sid}/start", headers=admin).json()["status"] == "running"
    wait_for(
        lambda: client.get(f"/sessions/{sid}/snapshot").json()["market"]["best_ask"] is not None
    )

    res = client.post(
        f"/sessions/{sid}/orders", json={"side": "BUY", "type": "MARKET", "qty": 5}, headers=me
    )
    body = res.json()
    assert res.status_code == 200 and body["status"] == "ACCEPTED" and body["filled_qty"] == 5

    limit = client.post(
        f"/sessions/{sid}/orders",
        json={"side": "BUY", "type": "LIMIT", "qty": 3, "price": 90.0},
        headers=me,
    ).json()
    assert limit["order_status"] == "NEW"
    account = client.get(f"/sessions/{sid}/me", headers=me).json()
    assert account["position"] == 5 and len(account["open_orders"]) == 1
    cancel = client.delete(f"/sessions/{sid}/orders/{limit['order_id']}", headers=me).json()
    assert cancel["status"] == "CANCELLED"

    snap = client.get(f"/sessions/{sid}/snapshot").json()
    assert snap["session"]["status"] == "running" and snap["market"]["bids"]
    rows = client.get(f"/sessions/{sid}/leaderboard").json()
    assert any(r["participant_id"] == pid and r["kind"] == "human" for r in rows)

    assert client.post(f"/sessions/{sid}/pause", headers=admin).json()["status"] == "paused"
    assert client.post(f"/sessions/{sid}/end", headers=admin).json()["status"] == "ended"
    report = client.get(f"/sessions/{sid}/report").json()
    assert report["session"]["status"] == "ended"
    assert {"leaderboard", "pnl_history", "surveillance"} <= set(report)
    events = client.get(f"/sessions/{sid}/events", params={"from_seq": 0, "limit": 50}).json()
    assert events["events"][0]["type"] == "session_state"
    assert events["next_from_seq"] == min(50, events["last_seq"])
    assert [e["seq"] for e in events["events"]] == list(range(1, events["next_from_seq"] + 1))


def test_rejections_have_reasons(client):
    sid, admin = create(client)
    _, me = join(client, sid)
    client.post(f"/sessions/{sid}/start", headers=admin)
    cases = [
        ({"side": "BUY", "type": "LIMIT", "qty": 1, "price": 100.005}, "INVALID_PRICE"),
        ({"side": "BUY", "type": "LIMIT", "qty": 1}, "INVALID_PRICE"),
        ({"side": "BUY", "type": "LIMIT", "qty": 0, "price": 100.0}, "INVALID_QTY"),
        ({"side": "BUY", "type": "LIMIT", "qty": 1, "price": 150.0}, "PRICE_BAND"),
        ({"side": "SELL", "type": "LIMIT", "qty": 501, "price": 100.0}, "INVALID_QTY"),
    ]
    for body, reason in cases:
        res = client.post(f"/sessions/{sid}/orders", json=body, headers=me).json()
        assert res == {**res, "status": "REJECTED", "reject_reason": reason}, body
        time.sleep(0.21)  # stay under the 5 orders/s human rate limit


def test_auth_is_enforced(client):
    sid, admin = create(client)
    other_sid, other_admin = create(client)
    _, me = join(client, sid)
    assert client.post(f"/sessions/{sid}/start").status_code == 403
    assert client.post(f"/sessions/{sid}/start", headers=other_admin).status_code == 403
    assert client.post(f"/sessions/{sid}/start", headers=me).status_code == 403
    order = {"side": "BUY", "type": "MARKET", "qty": 1}
    assert client.post(f"/sessions/{sid}/orders", json=order).status_code == 401
    assert client.post(f"/sessions/{other_sid}/orders", json=order, headers=me).status_code == 401
    assert client.post(f"/sessions/{sid}/orders", json=order, headers=admin).status_code == 401
    assert client.get("/sessions/nope/snapshot").status_code == 404


def test_invalid_session_bodies(client):
    bad_duration = {**DEMO, "duration_s": 30}
    assert client.post("/sessions", json=bad_duration).status_code == 422
    no_lp = {**DEMO, "bots": [{"type": "noise", "count": 2}]}
    res = client.post("/sessions", json=no_lp)
    assert res.status_code == 422 and "liquidity" in res.json()["detail"]
    assert client.post("/sessions", json={**DEMO, "bots": [{"type": "whale"}]}).status_code == 422


def test_concurrent_session_cap(client):
    manager.settings.max_concurrent_sessions = 2
    try:
        create(client)
        sid, admin = create(client)
        assert client.post("/sessions", json=DEMO).status_code == 429
        client.post(f"/sessions/{sid}/end", headers=admin)
        create(client)
    finally:
        manager.settings.max_concurrent_sessions = 50


def test_kill_switch_reset_endpoint(client):
    sid, admin = create(client)
    managed = manager.get(sid)
    managed.session.engine.kill_switch("spoofer-1", 0, "test")
    url = f"/sessions/{sid}/admin/reset_kill/spoofer-1"
    assert client.post(url).status_code == 403
    assert client.post(url, headers=admin).json()["kill_switched"] is False
    assert client.post(url, headers=admin).status_code == 404


def test_websocket_streams_book_trades_account_and_alerts(client):
    sid, admin = create(client)
    _, me = join(client, sid)
    token = me["Authorization"].split()[1]
    client.post(f"/sessions/{sid}/start", headers=admin)
    seen: dict[str, dict] = {}
    with client.websocket_connect(f"/ws/sessions/{sid}?token={token}") as ws:
        ws.send_json({"type": "ping"})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            msg = ws.receive_json()
            if msg["type"] == "trade" and not msg.get("trades"):
                continue
            seen.setdefault(msg["type"], msg)
            if {"pong", "book", "trade", "account", "leaderboard", "session", "candle"} <= set(
                seen
            ):
                break
    assert {"pong", "book", "trade", "account", "leaderboard", "session", "candle"} <= set(seen)
    assert seen["book"]["bids"] and seen["account"]["participant_id"].startswith("human-")
    trade = seen["trade"]["trades"][0]
    assert set(trade) == {"id", "ts_ms", "price", "qty", "aggressor"}, "the tape is anonymous"


def test_websocket_unknown_session(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/sessions/nope") as ws:
        ws.receive_json()


def test_llm_agent_live_over_websocket_and_agents_endpoint(client):
    body = {**DEMO, "llm_agents": [{"type": "market_maker", "model_tier": "fast"}]}
    sid, admin = create(client, body)
    cfg = client.get("/config").json()
    assert cfg["llm_provider"] == "mock" and cfg["llm_ready"]
    client.post(f"/sessions/{sid}/start", headers=admin)
    with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
        deadline = time.monotonic() + 10
        decision = None
        while time.monotonic() < deadline and decision is None:
            msg = ws.receive_json()
            if msg["type"] == "agent_decision" and msg["decisions"]:
                decision = msg["decisions"][0]
    assert decision is not None, "the agent decided within a few seconds"
    assert decision["display_name"] == "AI Market Maker" and decision["tool_calls"]
    agents = client.get(f"/sessions/{sid}/agents").json()
    assert agents[0]["stats"]["decisions"] >= 1 and agents[0]["budget"]["session_cap_usd"] == 0.5
    rows = client.get(f"/sessions/{sid}/leaderboard").json()
    assert any(r["kind"] == "llm" for r in rows)


def test_unknown_agent_type_rejected(client):
    body = {**DEMO, "llm_agents": [{"type": "oracle"}]}
    assert client.post("/sessions", json=body).status_code == 422
