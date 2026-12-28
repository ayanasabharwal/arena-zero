"""Live model check: one real decision through the whole pipeline, end to end.

Uses the LLM settings in ``.env``. It builds a small market, lets it run for a few seconds, then
asks each AI agent for one real decision: the same prompt, tool schemas, budget guard, risk checks
and logging as a live session. It prints the full model-call record (latency, tokens, cost, the tool
calls the model asked for and what the exchange did with each) so you can see it worked.
"""

from __future__ import annotations

import asyncio
import json

from app.agents.runner import agent_turn
from app.config import get_settings
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig


def run_check(
    tier: str = "fast", agents: tuple[str, ...] = ("market_maker", "directional")
) -> dict:
    """Run one real decision per agent and return what happened."""
    cfg = get_settings().agent_config()
    problem = cfg.validate({tier})
    if cfg.provider == "mock":
        problem = "LLM_PROVIDER is mock: set it to openai (HKUST) or anthropic in .env first"
    if problem:
        return {"ok": False, "provider": cfg.provider, "problem": problem, "calls": []}
    config = SessionConfig(
        name="Live model check",
        duration_s=60,
        bots=[BotSpec("liquidity", 2), BotSpec("noise", 3), BotSpec("momentum", 1)],
        llm_agents=[AgentSpec(a, tier) for a in agents],
        seed=3,
    )
    session = Session(config, agent_config=cfg)
    session.start()
    for _ in range(30):  # 3 simulated seconds of market so there is a book and a tape
        session.step()

    async def decide() -> None:
        for agent in session.agents:
            await agent_turn(session, agent)

    asyncio.run(decide())
    calls = []
    for rec in session.model_calls:
        calls.append(
            {
                "agent": rec["agent_id"],
                "model": rec["model"],
                "mode": rec["mode"],
                "latency_ms": rec["latency_ms"],
                "tokens_in": rec["tokens_in"],
                "tokens_out": rec["tokens_out"],
                "cost_usd": rec["cost_usd"],
                "error": rec["error"],
                "requested": rec["requested_tool_calls"],
                "executed": [
                    {"name": c["name"], "status": c["result"].get("status")}
                    for c in rec["executed"]
                ],
                "response_text": rec["response_text"][:300],
            }
        )
    ok = bool(calls) and all(
        c["mode"] == "llm"
        and not c["error"]
        and c["requested"]
        and all(e["status"] != "ERROR" for e in c["executed"])
        for c in calls
    )
    return {
        "ok": ok,
        "provider": cfg.provider,
        "base_url": cfg.base_url or "(provider default)",
        "budget": session.budget.status(),
        "limits": {"max_output_tokens": cfg.max_output_tokens, "timeout_s": cfg.timeout_s},
        "calls": calls,
    }


def print_check(result: dict) -> None:
    """Human-readable output for the CLI."""
    print(f"Provider: {result['provider']}  {result.get('base_url', '')}")
    if result.get("limits"):
        lim = result["limits"]
        print(f"Limits: {lim['max_output_tokens']} output tokens, {lim['timeout_s']:g}s timeout")
    if result.get("problem"):
        print(f"Not run: {result['problem']}")
        return
    for c in result["calls"]:
        print(f"\n{c['agent']}  model={c['model']}  mode={c['mode']}")
        if c["error"]:
            print(f"  ERROR: {c['error']}")
            continue
        print(
            f"  latency {c['latency_ms']} ms, tokens {c['tokens_in']} in / {c['tokens_out']} out, "
            f"cost ${c['cost_usd']:.5f}"
        )
        for req, ex in zip(c["requested"], c["executed"], strict=False):
            detail = f" ({ex['detail']})" if ex.get("detail") else ""
            print(f"  {req['name']}({json.dumps(req['args'])[:120]}) -> {ex['status']}{detail}")
        if c["response_text"]:
            print(f"  said: {c['response_text']}")
    print(
        "\nRESULT: "
        + (
            "PASS: real model calls worked end to end."
            if result["ok"]
            else "FAIL: see the errors above."
        )
    )


def balance() -> dict:
    """Remaining credit at the provider: HKUST ``/balance`` or OpenRouter ``/key``."""
    import httpx

    cfg = get_settings().agent_config()
    if cfg.provider == "mock" or not cfg.api_key:
        return {"ok": False, "problem": "no real provider configured in .env"}
    base = (cfg.base_url or "").rstrip("/")
    if "openrouter.ai" in base:
        url = f"{base}/key"
    elif base:
        url = f"{base}/balance"
    else:
        return {"ok": False, "problem": "this provider has no balance endpoint the app knows"}
    if cfg.auth_header == "api-key":
        headers = {"api-key": cfg.api_key}
    else:
        headers = {"Authorization": f"Bearer {cfg.api_key}"}
    try:
        res = httpx.get(url, headers=headers, timeout=15)
    except httpx.HTTPError as exc:
        return {"ok": False, "problem": f"could not reach {url}: {exc}"}
    try:
        body = res.json()
    except ValueError:
        body = res.text[:500]
    return {"ok": res.status_code == 200, "status": res.status_code, "url": url, "body": body}
