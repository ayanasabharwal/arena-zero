"""Agent and workflow export for the submission pack.

Writes, from the code itself, everything an outside reviewer needs to see how the AI agents work:
every system prompt (with each objective filled in), the tool schemas, the agent API, the decision
workflow, the limits, and the version record. Nothing here is written by hand, so it can't drift.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.agents import AGENT_TYPES
from app.agents.base import FIRST_DECISION_MS
from app.agents.llm_client import AgentConfig
from app.agents.tools import MAX_TOOL_CALLS, READ_TOOLS, TOOL_SCHEMAS
from app.api import gateway
from app.versions import prompt_sha, versions

WORKFLOW = {
    "name": "Arena Zero agent decision loop",
    "steps": [
        {
            "step": "context",
            "what": "The exchange reads get_market_snapshot() and get_my_account() for the agent "
            "and puts the results in the prompt (plus the memory summary if memory is on).",
        },
        {
            "step": "budget check",
            "what": "The worst-case cost of the call is checked against the session and daily "
            "caps. If it doesn't fit, the agent switches to its rule-based fallback for good.",
        },
        {
            "step": "model call",
            "what": "One call with the system prompt, the user prompt and the tool schemas, with "
            "a hard timeout. A slow or failed call skips the turn with no orders.",
        },
        {
            "step": "validate and execute",
            "what": "At most six tool calls run, in order, through the same risk checks as a human "
            "order: position limit, order size, price band, rate limit, kill switch.",
        },
        {
            "step": "log",
            "what": "An agent_decision event (rationale, every tool call and its result, tokens, "
            "cost, latency) goes into the event log, and the full prompt and response go into "
            "the model-call records.",
        },
        {
            "step": "surveillance",
            "what": "Surveillance processes the new orders like anyone else's; it can warn or "
            "kill-switch the agent. The kill switch is enforced by the exchange.",
        },
    ],
}


def export_agents(out_dir: Path) -> list[Path]:
    """Write the export files. Returns the paths written."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def put(name: str, data: object) -> None:
        path = out_dir / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(path)

    agents = []
    cfg = AgentConfig()
    for cls in AGENT_TYPES.values():
        for objective in cls.objectives:
            agent = cls("export", cls.label, "fast", cfg, None, None, objective=objective)  # type: ignore[arg-type]
            name = f"prompt_{cls.agent_type}_{objective}.md"
            put(name, agent.system_prompt)
            agents.append(
                {
                    "agent_type": cls.agent_type,
                    "label": cls.label,
                    "objective": objective,
                    "prompt_file": name,
                    "prompt_version": agent.prompt_version,
                    "prompt_sha": prompt_sha(agent.system_prompt),
                }
            )
    put("agents.json", agents)
    put("tool_schemas.json", TOOL_SCHEMAS)
    put(
        "limits.json",
        {
            "max_tool_calls_per_decision": MAX_TOOL_CALLS,
            "context_tools_read_by_the_exchange": list(READ_TOOLS),
            "default_max_output_tokens": cfg.max_output_tokens,
            "first_decision_ms": FIRST_DECISION_MS,
            "default_decision_interval_s": cfg.decision_interval_s,
            "default_timeout_s": cfg.timeout_s,
            "default_session_budget_usd": cfg.session_budget_usd,
            "default_daily_budget_usd": cfg.daily_budget_usd,
        },
    )
    put("agent_api.json", gateway.meta())
    put("workflow.json", WORKFLOW)
    put("versions.json", versions())
    return written
