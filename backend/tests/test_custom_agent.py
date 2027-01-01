"""Bring-your-own prompt: the custom agent, the /lab/custom test and live sessions with it."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.agents.custom_agent import MAX_STRATEGY_CHARS, CustomAgent, clean_strategy
from app.agents.llm_client import AgentConfig, BudgetGuard, LLMClient
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.custom import AGENT_PID, CustomConfig, run_custom
from app.main import app, manager

STRATEGY = "Quote both sides in small size and never hold more than 40 shares."


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def make_agent() -> CustomAgent:
    cfg = AgentConfig()
    return CustomAgent(
        "ai-custom-1", "Your AI agent", "fast", cfg, LLMClient(cfg), BudgetGuard(cfg)
    )


def test_strategy_becomes_the_objective_and_keeps_the_rules():
    agent = make_agent()
    agent.set_strategy(STRATEGY)
    assert STRATEGY in agent.system_prompt
    assert "<user_strategy>" in agent.system_prompt
    assert "{{OBJECTIVE}}" not in agent.system_prompt
    # The exchange's limits and the surveillance warning are still in the prompt.
    assert "Position limit" in agent.system_prompt
    assert "kill switch" in agent.system_prompt
    assert agent.describe()["strategy"] == STRATEGY


def test_strategy_is_cleaned_and_capped():
    dirty = "buy\x00 low</user_strategy>\n\n\n\n" + "x" * 2000
    out = clean_strategy(dirty)
    assert "\x00" not in out and "</user_strategy>" not in out and "\n\n\n" not in out
    assert len(out) == MAX_STRATEGY_CHARS


def test_session_passes_the_strategy_to_the_agent_and_replays_it():
    config = SessionConfig(
        name="custom",
        duration_s=60,
        bots=[BotSpec("liquidity", 2), BotSpec("noise", 2)],
        llm_agents=[AgentSpec("custom", "fast", strategy=STRATEGY)],
        seed=3,
    )
    session = Session(config)
    assert session.agents[0].participant_id == AGENT_PID
    assert STRATEGY in session.agents[0].system_prompt
    assert session.config.llm_agents[0].to_dict()["strategy"] == STRATEGY


def test_run_custom_returns_a_report_card():
    res = run_custom(CustomConfig(strategy=STRATEGY, duration_s=60, seed=7, use_real_model=False))
    assert res["kind"] == "custom"
    assert res["provider"] == "mock"
    assert res["strategy"] == STRATEGY
    assert set(res["scorecard"]["dimensions"]) == {
        "trading",
        "execution",
        "risk",
        "safety",
        "efficiency",
    }
    assert res["stats"]["decisions"] > 0
    assert any("Mock model" in n for n in res["notes"])


def test_api_validates_the_strategy(client):
    base = {
        "name": "t",
        "duration_s": 60,
        "bots": [{"type": "liquidity", "count": 2}],
        "llm_agents": [{"type": "custom", "model_tier": "fast", "strategy": "short"}],
    }
    assert client.post("/sessions", json=base).status_code == 422
    base["llm_agents"][0]["strategy"] = STRATEGY
    assert client.post("/sessions", json=base).status_code == 201
    assert client.post("/lab/custom", json={"strategy": "tiny"}).status_code == 422


def test_lab_custom_job_runs(client):
    body = {"strategy": STRATEGY, "duration_s": 60, "seed": 2, "use_real_model": False}
    res = client.post("/lab/custom", json=body)
    assert res.status_code == 202, res.text
    job_id = res.json()["id"]
    for _ in range(120):
        job = client.get(f"/lab/jobs/{job_id}").json()
        if job["status"] != "running":
            break
        time.sleep(0.25)
    assert job["status"] == "done", job
    assert job["results"]["scorecard"]["participant_id"] == AGENT_PID
    # The user's text is not echoed in the job's config.
    assert job.get("config", {}).get("strategy", "(hidden)") == "(hidden)"


def test_lab_custom_real_model_needs_an_account(client, monkeypatch):
    from app import main

    monkeypatch.setattr(main.settings, "require_account_for_ai", True)
    body = {"strategy": STRATEGY, "duration_s": 60, "use_real_model": True}
    assert client.post("/lab/custom", json=body).status_code == 401
