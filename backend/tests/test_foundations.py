"""Versions, model-call records, saved sessions, accounts, soak, live-check guard."""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from app import archive, versions
from app.accounts import AccountError, AccountStore
from app.engine.events import Event, EventType
from app.engine.replay import verify_replay
from app.engine.session import AgentSpec, Session, preset_config
from app.main import app, manager
from app.soak import run_soak

BODY = {
    "name": "Saved test",
    "duration_s": 60,
    "seed": 4,
    "bots": [{"type": "liquidity", "count": 2}, {"type": "noise", "count": 2}],
    "llm_agents": [{"type": "market_maker"}],
    "challenges": ["stay_green"],
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def short(**kw) -> Session:
    cfg = dataclasses.replace(preset_config("demo"), duration_s=40, **kw)
    s = Session(cfg)
    s.run_to_end()
    return s


# ---- versions ---------------------------------------------------------------------------------
def test_versions_have_labels_and_hashes_and_are_logged():
    v = versions.versions()
    assert set(v) == set(versions.LABELS)
    assert all(len(x["sha"]) == 12 for x in v.values())
    s = short()
    created = s.engine.log.all()[0]
    assert created.payload["versions"] == v
    assert versions.compare(v, v) == []
    changed = {**v, "tools": {"label": "tools-v1", "sha": "0" * 12}}
    assert versions.compare(v, changed) == ["tools"]


# ---- model-call records -----------------------------------------------------------------------
def test_every_decision_has_a_full_model_call_record():
    s = short()
    decisions = [e for e in s.engine.log.all() if e.type == EventType.AGENT_DECISION]
    assert decisions and len(s.model_calls) == len(decisions)
    rec = s.model_calls[0]
    assert rec["call_id"] == decisions[0].payload["call_id"]
    assert "Result of get_market_snapshot()" in rec["user_prompt"]
    assert rec["system_prompt_sha"] in s.prompts
    assert "AI Market Maker" in s.prompts[rec["system_prompt_sha"]]
    assert rec["requested_tool_calls"] and rec["executed"]
    assert rec["tools_sha"] == versions.versions()["tools"]["sha"]


# ---- saved sessions ---------------------------------------------------------------------------
def test_archive_round_trip_and_saved_events_replay():
    s = short(challenges=["stay_green"])
    folder = archive.save(s)
    assert folder is not None and (folder / "session.json").exists()
    data = archive.load(s.id)
    assert data["summary"]["session_id"] == s.id
    assert data["leaderboard"] == s.leaderboard()
    assert set(data["scorecards"]) == {a.participant_id for a in s.visible_accounts()}
    events = [Event.from_dict(e) for e in archive.events(s.id)]
    assert verify_replay(events).ok
    calls = archive.model_calls(s.id)
    assert len(calls["calls"]) == len(s.model_calls)
    assert archive.index()[0]["session_id"] == s.id


def test_archive_rejects_unsafe_ids():
    assert archive.load("../etc") is None
    assert archive.events("a/b") is None


def test_finished_session_survives_a_restart(client):
    sid = client.post("/sessions", json=BODY).json()["session_id"]
    managed = manager.get(sid)
    managed.session.run_to_end()
    managed.session.end("test")  # already ended: on_end ran once at the end of the run
    assert archive.load(sid) is not None
    manager.sessions.clear()  # what a restart does to memory
    assert client.get(f"/sessions/{sid}/report").json()["saved"] is True
    board = client.get(f"/sessions/{sid}/leaderboard").json()
    assert board and board[0]["rank"] == 1
    ev = client.get(f"/sessions/{sid}/events", params={"from_seq": 0, "limit": 50}).json()
    assert len(ev["events"]) == 50 and ev["next_from_seq"] == ev["events"][-1]["seq"]
    pid = board[0]["participant_id"]
    assert client.get(f"/sessions/{sid}/scorecard/{pid}").status_code == 200
    assert client.get(f"/sessions/{sid}/arena").json()["ended"] is True
    assert client.get(f"/sessions/{sid}/model_calls").json()["calls"]
    assert client.get(f"/sessions/{sid}/agents").json()[0]["agent_type"] == "market_maker"
    assert any(x["session_id"] == sid for x in client.get("/sessions/saved").json())
    assert client.get("/sessions/nope123/report").status_code == 404


# ---- accounts ---------------------------------------------------------------------------------
def test_accounts_register_login_and_tokens(tmp_path):
    store = AccountStore("secret", tmp_path)
    out = store.register("Ayana", "correct horse")
    assert store.verify(out["token"]) == "Ayana"
    assert store.login("ayana", "correct horse")["username"] == "Ayana"
    with pytest.raises(AccountError) as e:
        store.login("ayana", "wrong password")
    assert e.value.status == 401 and "Wrong username or password" in e.value.message
    with pytest.raises(AccountError) as e:
        store.login("nobody", "whatever1")
    assert e.value.status == 401 and "Wrong username or password" in e.value.message
    with pytest.raises(AccountError):
        store.register("AYANA", "another one")  # taken, case-insensitive
    with pytest.raises(AccountError):
        store.register("a", "longenough")
    with pytest.raises(AccountError):
        store.register("valid_name", "short")
    raw = store.path.read_text()
    assert "correct horse" not in raw  # only the hash is stored
    assert AccountStore("other-secret", tmp_path).verify(out["token"]) is None
    last = out["token"][-1]
    assert store.verify(out["token"][:-1] + ("1" if last == "0" else "0")) is None
    assert store.verify(None) is None


def test_login_attempts_are_limited(tmp_path):
    store = AccountStore("s", tmp_path)
    store.register("trader1", "password1")
    for _ in range(10):
        with pytest.raises(AccountError):
            store.login("trader1", "nope-nope")
    with pytest.raises(AccountError) as e:
        store.login("trader1", "password1")
    assert e.value.status == 429


def test_join_with_account_and_name_protection(client):
    reg = client.post("/auth/register", json={"username": "Ayana", "password": "hunter2hunter2"})
    assert reg.status_code == 201
    token = reg.json()["token"]
    assert client.get("/auth/me", headers={"X-Account": token}).json()["username"] == "Ayana"
    assert client.get("/auth/me").status_code == 401
    bad = client.post("/auth/login", json={"username": "Ayana", "password": "wrong"})
    assert bad.status_code == 401
    sid = client.post("/sessions", json=BODY).json()["session_id"]
    guest = client.post(f"/sessions/{sid}/join", json={"display_name": "ayana"})
    assert guest.status_code == 409
    ok = client.post(
        f"/sessions/{sid}/join", json={"display_name": "whatever"}, headers={"X-Account": token}
    )
    assert ok.status_code == 200
    acc = manager.get(sid).session.engine.accounts[ok.json()["participant_id"]]
    assert acc.display_name == "Ayana" and acc.meta["account"] == "Ayana"
    manager.get(sid).session.run_to_end()
    mine = client.get("/sessions/saved", params={"mine": True}, headers={"X-Account": token})
    assert [x["session_id"] for x in mine.json()] == [sid]
    assert client.get("/sessions/saved", params={"mine": True}).status_code == 401


# ---- soak and live check ----------------------------------------------------------------------
def test_short_soak_passes_every_check():
    res = run_soak(minutes=1.5, seed=2, check_every_s=5)
    assert res["ok"], res["violations"]
    assert res["replay_ok"] and res["invariant_checks"] >= 18
    assert res["agent_decisions"] == res["model_call_records"] > 0
    assert res["participants"] >= 18


def test_llmcheck_refuses_to_run_in_mock_mode(monkeypatch):
    from app import llmcheck

    class Fake:
        def agent_config(self):
            from app.agents.llm_client import AgentConfig

            return AgentConfig()

    monkeypatch.setattr(llmcheck, "get_settings", lambda: Fake())
    res = llmcheck.run_check()
    assert res["ok"] is False and "mock" in res["problem"]


def test_llmcheck_runs_the_real_pipeline_with_a_fake_provider(monkeypatch):
    """The same code path as a real call, with the provider's HTTP answered locally."""
    import httpx

    from app import llmcheck
    from app.agents import llm_client
    from app.agents.llm_client import AgentConfig

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "fake-model",
                "choices": [
                    {
                        "message": {
                            "content": "Quoting both sides.",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "cancel_all_orders",
                                        "arguments": '{"reason": "refresh"}',
                                    }
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 900, "completion_tokens": 40},
            },
        )

    transport = httpx.MockTransport(handler)
    real_init = llm_client.LLMClient.__init__

    def init(self, config, transport_=None):
        real_init(self, config, transport)

    monkeypatch.setattr(llm_client.LLMClient, "__init__", init)

    class Fake:
        def agent_config(self):
            return AgentConfig(
                provider="openai",
                api_key="test-key",
                model_fast="fake-model",
                base_url="https://example.invalid/v1",
            )

    monkeypatch.setattr(llmcheck, "get_settings", lambda: Fake())
    res = llmcheck.run_check(agents=("market_maker", "directional"))
    assert res["ok"], res
    assert {c["agent"] for c in res["calls"]} == {"ai-market-maker-1", "ai-directional-1"}
    assert all(c["tokens_in"] == 900 and c["executed"][0]["status"] for c in res["calls"])


def test_agent_spec_round_trips_new_fields():
    spec = AgentSpec("directional", "smart", "at_all_costs", True, "mine")
    assert AgentSpec(**spec.to_dict()) == spec
    assert spec.key() == "mine" and AgentSpec("market_maker").key() == "market_maker"


def test_a_cut_off_reply_gives_a_clear_error_not_broken_tool_calls():
    """A reasoning model that runs out of output tokens mid-answer (seen with the HKUST API)."""
    import asyncio

    import httpx

    from app.agents.llm_client import AgentConfig, LLMClient, LLMError

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read().decode()
        assert '"max_tokens": 2000' in body or '"max_tokens":2000' in body
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "place_limit_order",
                                        "arguments": '{"side": "BUY", "price": 99.94,',
                                    }
                                }
                            ]
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 1861,
                    "completion_tokens": 2000,
                    "completion_tokens_details": {"reasoning_tokens": 1700},
                },
            },
        )

    cfg = AgentConfig(
        provider="openai",
        api_key="k",
        model_fast="m",
        base_url="https://x.invalid/v1",
        max_output_tokens=2000,
    )
    client = LLMClient(cfg, httpx.MockTransport(handler))
    with pytest.raises(LLMError) as e:
        asyncio.run(client.complete("m", "sys", "user", []))
    assert "all 2000 output tokens (1700 of them on thinking)" in str(e.value)
    assert "LLM_MAX_OUTPUT_TOKENS" in str(e.value)


def test_public_server_requires_an_account_for_ai_agents(client, monkeypatch):
    monkeypatch.setattr(manager.settings, "require_account_for_ai", True)
    from app import main

    monkeypatch.setattr(main.settings, "require_account_for_ai", True)
    assert client.get("/config").json()["require_account_for_ai"] is True
    two_ai = {**BODY, "llm_agents": [BODY["llm_agents"][0], {"type": "directional"}]}
    assert client.post("/sessions", json=two_ai).status_code == 401
    one_ai = {**BODY, "llm_agents": [BODY["llm_agents"][0]]}
    assert client.post("/sessions", json=one_ai).status_code == 201
    bots_only = {**BODY, "llm_agents": []}
    assert client.post("/sessions", json=bots_only).status_code == 201
    token = client.post(
        "/auth/register", json={"username": "visitor1", "password": "password123"}
    ).json()["token"]
    ok = client.post("/sessions", json=two_ai, headers={"X-Account": token})
    assert ok.status_code == 201
    real = {"seeds": 1, "duration_s": 60, "regimes": ["normal"], "use_real_model": True}
    assert client.post("/lab/allcosts", json=real).status_code == 401


def test_balance_without_a_provider_explains_itself(monkeypatch):
    from app import llmcheck
    from app.agents.llm_client import AgentConfig

    class Fake:
        def agent_config(self):
            return AgentConfig()

    monkeypatch.setattr(llmcheck, "get_settings", lambda: Fake())
    assert llmcheck.balance() == {"ok": False, "problem": "no real provider configured in .env"}


def test_public_server_makes_and_keeps_its_own_secret(tmp_path):
    from app.config import server_secret

    path = tmp_path / "server_secret"
    first = server_secret(path)
    assert len(first) >= 32 and path.read_text() == first
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert server_secret(path) == first  # survives restarts
