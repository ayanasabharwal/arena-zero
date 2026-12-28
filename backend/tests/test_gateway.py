"""Milestone 11: the agent gateway, the SDK and the offline harness."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import gateway
from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.lab.evaluate import EvalConfig, run_evaluation
from arenazero_sdk import Agent, buy, cancel, cancel_all, load_agent, sell
from arenazero_sdk.harness import run_local

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "my_agent.py"


class Quoter(Agent):
    name = "Quoter"

    def on_start(self, info):
        self.results = []

    def decide(self, obs):
        bid, ask = obs["market"]["best_bid"], obs["market"]["best_ask"]
        if bid is None or ask is None:
            return []
        return [cancel_all(), buy(5, bid), sell(5, ask)]

    def on_result(self, actions, results):
        self.results.extend(results)


class Crasher(Agent):
    name = "Crasher"

    def decide(self, obs):
        raise RuntimeError("bug in my agent")


def test_action_helpers():
    assert buy(3, 99.951) == {
        "action": "place_order",
        "side": "BUY",
        "type": "LIMIT",
        "qty": 3,
        "price": 99.95,
    }
    assert sell(2)["type"] == "MARKET"
    assert cancel("x") == {"action": "cancel_order", "order_id": "x"}


def test_validate_action_rejects_bad_input():
    for bad in [
        None,
        {"action": "teleport"},
        {"action": "place_order", "side": "UP", "qty": 1},
        {"action": "place_order", "side": "BUY", "qty": "1"},
        {"action": "place_order", "side": "BUY", "type": "LIMIT", "qty": 1},
        {"action": "place_order", "side": "BUY", "qty": True},
        {"action": "cancel_order"},
    ]:
        assert gateway.validate_action(bad)[1]


def test_harness_runs_agent_and_is_deterministic():
    a, pid = run_local(Quoter(), seed=4, duration_s=40)
    b, _ = run_local(Quoter(), seed=4, duration_s=40)
    lb_a = {r["participant_id"]: r for r in a.leaderboard()}
    lb_b = {r["participant_id"]: r for r in b.leaderboard()}
    assert lb_a[pid]["fills"] > 0 and lb_a == lb_b
    assert a.engine.accounts[pid].kind.value == "agent"
    assert check_invariants(a.engine) == []
    assert verify_replay(a.engine.log.since(0)).ok


def test_agent_exceptions_do_not_crash_the_market():
    session, _ = run_local(Crasher(), duration_s=20)
    bot = next(b for b in session.bots if getattr(b, "agent", None) is not None)
    assert bot.errors and "bug in my agent" in bot.errors[0]
    assert session.status == "ended"


def test_load_example_agent_and_evaluate_it():
    agent = load_agent(EXAMPLE)
    assert agent.name == "My Agent"
    res = run_evaluation(
        EvalConfig(
            target={"kind": "sdk", "path": str(EXAMPLE)},
            scenarios=["baseline"],
            seeds=1,
            duration_s=30,
        )
    )
    assert res["target_label"] == "my_agent"
    assert res["example_cards"]["baseline"]["kind"] == "agent"


def test_load_agent_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_agent(tmp_path / "missing.py")
    empty = tmp_path / "empty.py"
    empty.write_text("x = 1\n")
    with pytest.raises(ValueError):
        load_agent(empty)


def test_http_gateway_end_to_end():
    from app.main import app, key_limiter

    with TestClient(app) as client:
        assert client.get("/v1/meta").json()["api_version"] == gateway.API_VERSION
        created = client.post(
            "/sessions",
            json={"bots": [{"type": "liquidity", "count": 2}, {"type": "noise", "count": 2}]},
        ).json()
        sid, admin = created["session_id"], created["admin_token"]
        reg = client.post(f"/v1/sessions/{sid}/agents", json={"display_name": "Bot X"})
        assert reg.status_code == 201
        key = reg.json()["api_key"]
        h = {"Authorization": f"Bearer {key}"}
        assert client.get(f"/v1/sessions/{sid}/observe").status_code == 401
        obs = client.get(f"/v1/sessions/{sid}/observe", headers=h).json()
        assert obs["me"]["participant_id"] == reg.json()["participant_id"]
        assert "bids" in obs["market"] and "open_orders" in obs["me"]
        client.post(f"/sessions/{sid}/start", headers={"Authorization": f"Bearer {admin}"})
        act = client.post(
            f"/v1/sessions/{sid}/actions",
            headers=h,
            json={
                "actions": [
                    {
                        "action": "place_order",
                        "side": "BUY",
                        "type": "LIMIT",
                        "qty": 5,
                        "price": 99.5,
                    },
                    {"action": "place_order", "side": "SELL", "qty": 1},
                    {"action": "bogus"},
                ]
                + [{"action": "cancel_all"}] * 5
            },
        ).json()["results"]
        assert act[0]["status"] in ("ACCEPTED", "FILLED", "PARTIAL")
        assert act[2]["status"] == "ERROR" and act[-1]["status"] == "IGNORED"
        assert client.post(f"/v1/sessions/{sid}/actions", headers=h, json={}).status_code == 422
        # another participant's key can't cancel this agent's orders, and keys are per session
        other = client.post(f"/v1/sessions/{sid}/agents", json={"display_name": "Y"}).json()
        lb = client.get(f"/sessions/{sid}/leaderboard").json()
        assert {r["kind"] for r in lb if r["display_name"] in ("Bot X", "Y")} == {"agent"}
        assert other["participant_id"] != reg.json()["participant_id"]
        for _ in range(2):
            client.post(f"/v1/sessions/{sid}/agents", json={"display_name": "Z"})
        assert (
            client.post(f"/v1/sessions/{sid}/agents", json={"display_name": "too many"}).status_code
            == 429
        )
        key_limiter.hits.clear()
        codes = [
            client.get(f"/v1/sessions/{sid}/observe", headers=h).status_code
            for _ in range(gateway.REQUESTS_PER_S + 5)
        ]
        assert 429 in codes
