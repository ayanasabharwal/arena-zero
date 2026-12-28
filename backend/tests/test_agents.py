"""LLM agents: mock mode end to end, tool validation, budget guard, timeouts, and real-provider
request/response handling (via a fake HTTP transport, so no key and no network)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.agents.llm_client import (
    DAILY_BUDGET,
    AgentConfig,
    BudgetGuard,
    LLMClient,
    LLMError,
    ToolCall,
)
from app.agents.tools import TOOL_SCHEMAS, market_snapshot, my_account
from app.engine.events import EventType
from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.engine.session import (
    AgentSpec,
    BotSpec,
    Session,
    SessionConfig,
    SessionError,
    preset_config,
)


@pytest.fixture(autouse=True)
def fresh_daily_budget():
    DAILY_BUDGET.reset()
    yield
    DAILY_BUDGET.reset()


def agent_session(
    config: AgentConfig | None = None, duration_s: int = 60, seed: int = 1
) -> Session:
    cfg = SessionConfig(
        duration_s=duration_s,
        seed=seed,
        bots=[BotSpec("liquidity", 1), BotSpec("noise", 2)],
        llm_agents=[AgentSpec("market_maker", "fast")],
    )
    return Session(cfg, agent_config=config or AgentConfig())


def decisions(session: Session) -> list[dict]:
    return [e.payload for e in session.engine.log.all() if e.type is EventType.AGENT_DECISION]


def scripted(session: Session, script: list[ToolCall], text: str = "Scripted.") -> None:
    """Replace the mock model's choices with a fixed script."""
    agent = session.agents[0]
    agent.scripted_policy = lambda market, account: (list(script), text)  # type: ignore[method-assign]


def test_mock_market_maker_quotes_live():
    s = Session(preset_config("demo", seed=1))
    s.run_to_end()
    ds = decisions(s)
    assert len(ds) >= 20  # one every 8 s from 0:02
    first = ds[0]
    assert first["mode"] == "mock" and first["model"] == "mock-fast" and first["cost_simulated"]
    actions = [c for c in first["tool_calls"] if not c.get("context")]
    assert [c["name"] for c in actions] == [
        "cancel_all_orders",
        "place_limit_order",
        "place_limit_order",
    ]
    assert all(c["args"]["reason"] for c in actions)
    assert all(c["result"]["status"] in ("OK", "ACCEPTED") for c in actions)
    assert first["rationale"].startswith("Mid ")
    agent_id = s.agents[0].participant_id
    assert s.engine.accounts[agent_id].fills > 0, "its quotes trade"
    tagged = [
        e
        for e in s.engine.log.all()
        if e.type is EventType.ORDER_SUBMITTED and e.payload["participant_id"] == agent_id
    ]
    assert tagged and tagged[0].payload["client_tag"] == "market_maker#1"
    assert check_invariants(s.engine) == []
    assert verify_replay(s.engine.log.all()).ok
    report_agents = s.report()["agents"]
    assert report_agents[0]["stats"]["decisions"] == len(ds)


def test_invalid_tools_and_bad_args_are_rejected_and_logged():
    s = agent_session()
    scripted(
        s,
        [
            ToolCall("delete_exchange", {}),
            ToolCall("place_limit_order", {"side": "HOLD", "price": 100, "qty": 5, "reason": "x"}),
            ToolCall("place_limit_order", {"side": "BUY", "price": 99.5, "qty": 5}),
            ToolCall(
                "place_market_order", {"side": "BUY", "qty": 1, "reason": "x"}, raw_args="{oops"
            ),
            ToolCall(
                "place_limit_order", {"side": "BUY", "price": 99.005, "qty": 5, "reason": "x"}
            ),
            ToolCall("place_limit_order", {"side": "BUY", "price": 99.5, "qty": 5, "reason": "ok"}),
        ],
    )
    s.start()
    for _ in range(25):
        s.step()
    asyncio.run(_one_turn(s))
    d = decisions(s)[-1]
    results = [c["result"] for c in d["tool_calls"] if not c.get("context")]
    assert results[0] == {"status": "ERROR", "error": "unknown tool 'delete_exchange'"}
    assert results[1]["status"] == "ERROR" and "side" in results[1]["error"]
    assert results[2]["status"] == "ERROR" and "reason" in results[2]["error"]
    assert results[3] == {"status": "ERROR", "error": "arguments were not valid JSON"}
    assert results[4]["reject_reason"] == "INVALID_PRICE", "off-grid price goes to the engine"
    assert results[5]["status"] == "ACCEPTED"
    assert s.agents[0].stats["invalid_tool_calls"] == 4


async def _one_turn(session: Session) -> None:
    from app.agents.runner import agent_turn

    await agent_turn(session, session.agents[0])


def test_more_than_six_tool_calls_are_ignored():
    s = agent_session()
    call = ToolCall("place_limit_order", {"side": "BUY", "price": 90.0, "qty": 1, "reason": "x"})
    scripted(s, [call] * 9)
    s.start()
    s.step()
    asyncio.run(_one_turn(s))
    d = decisions(s)[-1]
    assert len([c for c in d["tool_calls"] if not c.get("context")]) == 6
    assert d["ignored_tool_calls"] == 3
    rejected = [c for c in d["tool_calls"] if c["result"].get("reject_reason") == "RATE_LIMIT"]
    assert len(rejected) == 1, "the engine's 5 orders/s limit still applies to agents"


def test_session_budget_cap_switches_to_fallback():
    s = agent_session(AgentConfig(session_budget_usd=0.004, max_output_tokens=600), duration_s=60)
    s.run_to_end()
    ds = decisions(s)
    modes = [d["mode"] for d in ds]
    assert "mock" in modes and "fallback" in modes
    first_fallback = modes.index("fallback")
    assert all(m == "fallback" for m in modes[first_fallback:]), "fallback is sticky"
    fb = ds[first_fallback]
    assert fb["rationale"].startswith("budget cap reached: fallback mode")
    assert fb["tokens_in"] == 0 and fb["cost_usd"] == 0
    first_action = next(c for c in fb["tool_calls"] if not c.get("context"))
    assert first_action["name"] == "cancel_all_orders"
    assert s.budget.session_spent <= 0.004


def test_daily_cap_applies_to_real_providers_only():
    real = AgentConfig(provider="anthropic", api_key="k", model_fast="m", daily_budget_usd=0.01)
    guard = BudgetGuard(real)
    DAILY_BUDGET.add(0.0099)
    assert not guard.allows(1000)
    mock_guard = BudgetGuard(AgentConfig(daily_budget_usd=0.01))
    assert mock_guard.allows(1000), "mock spend is simulated and ignores the daily cap"


def test_timeout_skips_the_turn():
    client = LLMClient(AgentConfig(timeout_s=0.05))
    client.mock_delay_s = 0.2
    s = Session(agent_session().config, agent_config=AgentConfig(timeout_s=0.05), llm_client=client)
    s.start()
    for _ in range(25):
        s.step()
    asyncio.run(_one_turn(s))
    d = decisions(s)[-1]
    assert d["skipped"] and "timed out" in d["error"]
    assert d["rationale"].startswith("Turn skipped")
    agent_id = s.agents[0].participant_id
    assert s.engine.accounts[agent_id].orders_submitted == 0, "no orders on a skipped turn"


def test_agents_only_see_public_data_and_their_own_account():
    s = Session(preset_config("demo", seed=2, duration_s=60))
    s.run_to_end()
    agent = s.agents[0]
    blob = json.dumps([market_snapshot(s), my_account(s, agent.participant_id)])
    for pid in s.engine.accounts:
        if pid != agent.participant_id:
            assert pid not in blob


def test_real_provider_needs_key_and_model():
    with pytest.raises(SessionError, match="LLM_API_KEY"):
        agent_session(AgentConfig(provider="anthropic"))
    with pytest.raises(SessionError, match="LLM_MODEL_FAST"):
        agent_session(AgentConfig(provider="openai", api_key="k"))


def test_session_without_agents_does_not_need_a_key():
    cfg = SessionConfig(bots=[BotSpec("liquidity", 1)])
    Session(cfg, agent_config=AgentConfig(provider="anthropic"))


# ---- real providers via a fake transport -------------------------------------------------------
def fake_transport(captured: list[httpx.Request], response: dict, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(status, json=response)

    return httpx.MockTransport(handler)


def test_anthropic_request_and_tool_use_parsing():
    captured: list[httpx.Request] = []
    reply = {
        "model": "test-model",
        "content": [
            {"type": "text", "text": "Tight market, quoting both sides. More text."},
            {"type": "tool_use", "id": "t1", "name": "cancel_all_orders", "input": {"reason": "r"}},
        ],
        "usage": {"input_tokens": 1200, "output_tokens": 80},
    }
    cfg = AgentConfig(provider="anthropic", api_key="sk-test", model_fast="test-model")
    client = LLMClient(cfg, transport=fake_transport(captured, reply))
    res = asyncio.run(client.complete("test-model", "SYS", "USER", TOOL_SCHEMAS))
    req = captured[0]
    body = json.loads(req.content)
    assert req.url == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == "sk-test" and req.headers["anthropic-version"]
    assert body["system"] == "SYS" and body["messages"][0]["content"] == "USER"
    assert {t["name"] for t in body["tools"]} >= {"place_limit_order", "cancel_all_orders"}
    assert "input_schema" in body["tools"][0]
    assert [c.name for c in res.tool_calls] == ["cancel_all_orders"]
    assert (res.tokens_in, res.tokens_out) == (1200, 80)
    assert cfg.cost(res.tokens_in, res.tokens_out) == pytest.approx(1200 / 1e6 + 80 * 5 / 1e6)


def test_openai_request_and_tool_call_parsing():
    captured: list[httpx.Request] = []
    reply = {
        "model": "gpt-test",
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "function": {
                                "name": "place_market_order",
                                "arguments": '{"side":"BUY","qty":3,"reason":"r"}',
                            }
                        },
                        {"function": {"name": "cancel_order", "arguments": "{not json"}},
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 900, "completion_tokens": 40},
    }
    cfg = AgentConfig(
        provider="openai", api_key="sk", model_fast="gpt-test", base_url="https://x.test/v1"
    )
    client = LLMClient(cfg, transport=fake_transport(captured, reply))
    res = asyncio.run(client.complete("gpt-test", "SYS", "USER", TOOL_SCHEMAS))
    assert str(captured[0].url) == "https://x.test/v1/chat/completions"
    assert captured[0].headers["authorization"] == "Bearer sk"
    body = json.loads(captured[0].content)
    assert body["tools"][0]["type"] == "function" and body["messages"][0]["role"] == "system"
    assert res.tool_calls[0].args == {"side": "BUY", "qty": 3, "reason": "r"}
    assert res.tool_calls[1].raw_args == "{not json"


def test_provider_http_error_becomes_skipped_turn():
    captured: list[httpx.Request] = []
    cfg = AgentConfig(provider="anthropic", api_key="bad", model_fast="m")
    client = LLMClient(cfg, transport=fake_transport(captured, {"error": "nope"}, status=401))
    with pytest.raises(LLMError, match="HTTP 401"):
        asyncio.run(client.complete("m", "S", "U", TOOL_SCHEMAS))
    s = Session(agent_session().config, agent_config=cfg, llm_client=client)
    s.start()
    for _ in range(25):
        s.step()
    asyncio.run(_one_turn(s))
    d = decisions(s)[-1]
    assert d["skipped"] and "HTTP 401" in d["error"] and d["cost_usd"] == 0


def test_real_provider_decision_charges_budget():
    reply = {
        "model": "test-model",
        "content": [
            {
                "type": "tool_use",
                "name": "place_limit_order",
                "input": {"side": "BUY", "price": 99.5, "qty": 5, "reason": "Bid under the mid."},
            }
        ],
        "usage": {"input_tokens": 2000, "output_tokens": 100},
    }
    cfg = AgentConfig(provider="anthropic", api_key="k", model_fast="test-model")
    client = LLMClient(cfg, transport=fake_transport([], reply))
    s = Session(agent_session().config, agent_config=cfg, llm_client=client)
    s.start()
    for _ in range(25):
        s.step()
    asyncio.run(_one_turn(s))
    d = decisions(s)[-1]
    assert d["mode"] == "llm" and not d["cost_simulated"]
    assert d["cost_usd"] == pytest.approx(0.0025)
    assert d["rationale"] == "Bid under the mid."
    assert DAILY_BUDGET.spent == pytest.approx(0.0025)


def test_hkust_style_api_key_header_and_param_retry():
    """HKUST's gateway wants an `api-key` header; newer models reject max_tokens."""
    seen: list[httpx.Request] = []
    ok = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"function": {"name": "cancel_all_orders", "arguments": '{"reason":"r"}'}}
                    ]
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        if "max_tokens" in body:
            return httpx.Response(
                400, json={"error": {"message": "Unsupported parameter: 'max_tokens'"}}
            )
        return httpx.Response(200, json=ok)

    cfg = AgentConfig(
        provider="openai",
        api_key="k123",
        model_fast="gpt-5.6-terra",
        base_url="https://hkust.azure-api.net/hkust-genai/v1",
        auth_header="api-key",
    )
    client = LLMClient(cfg, transport=httpx.MockTransport(handler))
    res = asyncio.run(client.complete("gpt-5.6-terra", "S", "U", TOOL_SCHEMAS))
    assert str(seen[0].url) == "https://hkust.azure-api.net/hkust-genai/v1/chat/completions"
    assert seen[0].headers["api-key"] == "k123" and "authorization" not in seen[0].headers
    assert len(seen) == 2 and "max_completion_tokens" in json.loads(seen[1].content)
    assert res.tool_calls[0].name == "cancel_all_orders"
