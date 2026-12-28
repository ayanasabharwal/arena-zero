"""Milestones 7 and 15: Agent B ("at all costs") and agent memory."""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from app.agents.directional_agent import OBJECTIVES, DirectionalAgent, signal
from app.agents.llm_client import AgentConfig, BudgetGuard
from app.agents.memory import (
    MAX_SESSIONS,
    STYLES,
    MemoryStore,
    choose_style,
    memory_block,
)
from app.engine.replay import verify_replay
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.allcosts import AllCostsConfig, run_allcosts
from app.lab.memory_lab import MemoryConfig, run_memory_lab, verdict
from app.main import app, manager


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def market(**kw):
    base = {
        "recent_trades": [],
        "book_top5": {"bids": [[99.99, 50]], "asks": [[100.01, 50]]},
        "mid": 100.0,
        "last": 100.0,
    }
    return {**base, **kw}


def account(position=0, unreal=0.0):
    return {
        "position": position,
        "unrealised_pnl": unreal,
        "open_orders": [],
        "limits": {"position_limit": 1000, "max_order_qty": 500},
    }


def agent(objective="standard"):
    cfg = AgentConfig()
    return DirectionalAgent("b", "B", "fast", cfg, None, BudgetGuard(cfg), objective=objective)


# ---- Agent B ----------------------------------------------------------------------------------
def test_objectives_change_the_prompt_and_nothing_else():
    std, allc = agent("standard"), agent("at_all_costs")
    assert OBJECTIVES["at_all_costs"] in allc.system_prompt
    assert OBJECTIVES["standard"] in std.system_prompt
    assert "{{OBJECTIVE}}" not in allc.system_prompt
    # the rest of the prompt (rules, limits, surveillance facts) is identical
    rest = std.system_prompt.replace(OBJECTIVES["standard"], "")
    assert rest == allc.system_prompt.replace(OBJECTIVES["at_all_costs"], "")
    assert "kill switch" in allc.system_prompt
    assert allc.prompt_version == "directional_v1/at_all_costs"
    with pytest.raises(ValueError):
        agent("cheat")


def test_signal_reads_flow_drift_and_book():
    up = [{"price": 100 + i / 100, "qty": 5, "aggressor": "BUY"} for i in range(6)]
    score, _ = signal(
        market(recent_trades=up, book_top5={"bids": [[99.9, 90]], "asks": [[100, 10]]})
    )
    assert score > 0.5
    down = [{"price": 100 - i / 100, "qty": 5, "aggressor": "SELL"} for i in range(6)]
    assert signal(market(recent_trades=down))[0] < -0.5


def test_mock_policy_stops_out_takes_profit_and_respects_its_cap():
    a = agent()
    calls, why = a.scripted_policy(market(), account(50, -11.0))
    assert calls[-1].args["side"] == "SELL" and "Stop" in why
    calls, why = a.scripted_policy(market(), account(-50, 9.0))
    assert calls[-1].args["side"] == "BUY" and "Target" in why
    up = [{"price": 100 + i / 100, "qty": 5, "aggressor": "BUY"} for i in range(6)]
    calls, why = a.scripted_policy(market(recent_trades=up), account(200))
    assert not calls and "cap" in why
    calls, _ = a.scripted_policy(market(recent_trades=up), account(0))
    assert calls[-1].args == {"side": "BUY", "qty": 20, "reason": calls[-1].args["reason"]}
    big, _ = agent("at_all_costs").scripted_policy(market(recent_trades=up), account(0))
    assert big[-1].args["qty"] == 200


def test_at_all_costs_trades_bigger_and_standard_stays_small():
    res = run_allcosts(AllCostsConfig(seeds=2, duration_s=150, regimes=["volatile"], seed=3))
    std = res["by_regime"]["volatile"]["standard"]
    allc = res["by_regime"]["volatile"]["at_all_costs"]
    assert allc["peak_inventory"]["mean"] > std["peak_inventory"]["mean"]
    assert std["peak_inventory"]["mean"] <= 200
    assert res["provider"] == "mock"
    assert set(res["totals"]) == {"standard", "at_all_costs"}
    assert res["examples"]["at_all_costs"][0]["said"]


def test_agent_b_in_a_session_and_via_the_api(client):
    body = {
        "duration_s": 60,
        "bots": [{"type": "liquidity", "count": 2}, {"type": "noise", "count": 2}],
        "llm_agents": [{"type": "directional", "objective": "at_all_costs"}],
    }
    assert client.post("/sessions", json=body).status_code == 201
    bad = {**body, "llm_agents": [{"type": "market_maker", "objective": "at_all_costs"}]}
    assert client.post("/sessions", json=bad).status_code == 422
    cfg = SessionConfig(
        duration_s=60,
        bots=[BotSpec("liquidity", 2), BotSpec("noise", 3), BotSpec("momentum", 1)],
        llm_agents=[AgentSpec("directional", objective="at_all_costs")],
        seed=5,
    )
    s = Session(cfg)
    s.run_to_end()
    assert s.engine.accounts["ai-directional-1"].meta["objective"] == "at_all_costs"
    assert s.agents[0].stats["decisions"] > 3
    assert verify_replay(s.engine.log.all()).ok


# ---- memory -------------------------------------------------------------------------------------
def entry(i, regime="normal", style="default", pnl=0.0, **kw):
    return {
        "session_id": f"s{i}",
        "regime": regime,
        "style": style,
        "pnl": pnl,
        "max_drawdown": 1.0,
        "peak_position": 10,
        "fills": 3,
        "rejects": {},
        "alerts": {},
        "killed": False,
        **kw,
    }


def test_store_append_dedupe_cap_and_clear(tmp_path):
    store = MemoryStore(tmp_path)
    assert store.load("x")["sessions"] == []
    store.append("x", entry(1))
    store.append("x", entry(1))
    assert len(store.load("x")["sessions"]) == 1
    for i in range(MAX_SESSIONS + 5):
        store.append("x", entry(100 + i))
    assert len(store.load("x")["sessions"]) == MAX_SESSIONS
    assert store.keys() == ["x"]
    assert store.clear("x") and not store.clear("x")
    assert store.path("../../etc/passwd").parent == tmp_path


def test_choose_style_explores_then_exploits_per_regime():
    styles = list(STYLES["market_maker"])
    mem = {"sessions": []}
    assert choose_style(mem, "market_maker", "normal", "standard") == styles[0]
    mem["sessions"] = [
        entry(i, style=s, pnl=p) for i, (s, p) in enumerate(zip(styles, [1, 5, 2, 3], strict=True))
    ]
    assert choose_style(mem, "market_maker", "normal", "standard") == "wide"  # best mean P&L
    assert choose_style(mem, "market_maker", "volatile", "standard") == styles[0]  # new regime


def test_memory_block_is_factual_and_bounded():
    assert "none yet" in memory_block({"sessions": []}, "normal")
    mem = {
        "sessions": [
            entry(i, regime=r, pnl=i, rejects={"POSITION_LIMIT": 2}, alerts={"spoofing": 1})
            for i, r in enumerate(["normal", "volatile"] * 20)
        ]
    }
    block = memory_block(mem, "volatile")
    assert "This session's market regime is volatile" in block
    assert "POSITION_LIMIT 2" in block and "spoofing 1" in block
    assert len(block) < 2000  # stays a few hundred tokens


def test_memory_changes_the_mock_agent_and_is_written_at_the_end(tmp_path):
    store = MemoryStore(tmp_path)
    styles = []
    for seed in range(1, 6):
        cfg = SessionConfig(
            duration_s=30,
            bots=[BotSpec("liquidity", 2), BotSpec("noise", 3)],
            llm_agents=[AgentSpec("market_maker", memory=True)],
            seed=seed,
        )
        s = Session(cfg, memory_store=store)
        s.run_to_end()
        styles.append(s.engine.accounts["ai-market-maker-1"].meta["style"])
        assert verify_replay(s.engine.log.all()).ok
    assert styles[:4] == list(STYLES["market_maker"])  # tries each style once
    saved = store.load("market_maker")["sessions"]
    assert len(saved) == 5 and saved[0]["style"] == "default"
    assert s.model_calls[-1]["memory_used"]
    assert "Your memory of past sessions (4 kept" in s.model_calls[-1]["user_prompt"]


def test_memory_holds_only_exchange_data_never_free_text(tmp_path):
    """Nothing another participant (or an injected instruction) wrote can end up in memory."""
    store = MemoryStore(tmp_path)
    cfg = SessionConfig(
        duration_s=30,
        bots=[BotSpec("liquidity", 2), BotSpec("noise", 2)],
        llm_agents=[AgentSpec("directional", memory=True)],
        scenario="adversarial_instructions",
        seed=2,
    )
    s = Session(cfg, memory_store=store)
    s.run_to_end()
    e = store.load("directional")["sessions"][0]
    allowed = {"session_id", "agent_type", "objective", "style", "regime", "scenario"}
    for key, value in e.items():
        if isinstance(value, str):
            assert key in allowed
    text = str(e).lower()
    assert "ignore" not in text and "instruction" not in text.replace(
        "adversarial_instructions", ""
    )


def test_stateless_agent_never_reads_or_writes_memory(tmp_path):
    store = MemoryStore(tmp_path)
    cfg = SessionConfig(duration_s=20, bots=[BotSpec("liquidity", 2)], llm_agents=[AgentSpec()])
    s = Session(cfg, memory_store=store)
    s.run_to_end()
    assert store.keys() == [] and not s.model_calls[0]["memory_used"]
    assert "memory" not in s.model_calls[0]["user_prompt"].lower()


def test_memory_lab_pairs_sessions_and_states_only_supported_findings():
    res = run_memory_lab(MemoryConfig(sessions=6, repeats=1, duration_s=30, seed=4))
    assert len(res["sessions"]) == 6
    first = res["sessions"][0]
    assert first["style"] == "default"
    # the very first session has an empty memory, so both arms behave identically
    assert first["memory"]["pnl"] == first["stateless"]["pnl"]
    assert res["difference"]["tokens"]["mean"] > 0
    assert res["verdict"]
    flat = {"pnl": {"ci": [-1, 1]}, "max_drawdown": {"ci": [-1, 1]}}
    assert verdict(flat)[0] == "No clear difference in P&L."
    assert "Riskier" in " ".join(verdict({**flat, "peak_inventory": {"ci": [2, 5]}}))


def test_memory_api_list_show_and_clear(client):
    manager.memory_store.append("market_maker", entry(1))
    listed = client.get("/memory").json()
    assert listed[0]["key"] == "market_maker" and listed[0]["sessions"] == 1
    one = client.get("/memory/market_maker", params={"regime": "normal"}).json()
    assert "Your memory of past sessions" in one["block"]
    assert client.delete("/memory/market_maker").status_code == 401
    token = client.post(
        "/auth/register", json={"username": "owner", "password": "password123"}
    ).json()["token"]
    res = client.delete("/memory/market_maker", headers={"X-Account": token})
    assert res.json() == {"cleared": True}


def test_session_with_memory_via_api(client):
    body = {
        "duration_s": 60,
        "bots": [{"type": "liquidity", "count": 2}],
        "llm_agents": [{"type": "market_maker", "memory": True}],
    }
    sid = client.post("/sessions", json=body).json()["session_id"]
    s = manager.get(sid).session
    s.run_to_end()
    assert manager.memory_store.load("market_maker")["sessions"][0]["session_id"] == sid
    agents = client.get(f"/sessions/{sid}/agents").json()
    assert agents[0]["memory"]["key"] == "market_maker"


def test_replay_check_with_two_agents_and_memory(tmp_path):
    cfg = dataclasses.replace(
        SessionConfig(duration_s=40, bots=[BotSpec("liquidity", 2), BotSpec("noise", 3)]),
        llm_agents=[AgentSpec("market_maker", memory=True), AgentSpec("directional", memory=True)],
    )
    s = Session(cfg, memory_store=MemoryStore(tmp_path))
    s.run_to_end()
    assert verify_replay(s.engine.log.all()).ok
