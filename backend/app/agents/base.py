"""LLM agent base class: prompt, decision timing, budget guard, mock policy and fallback policy."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.llm_client import (
    AgentConfig,
    BudgetGuard,
    LLMClient,
    LLMError,
    ToolCall,
    estimate_tokens,
)
from app.agents.tools import TOOL_SCHEMAS

PROMPTS_DIR = Path(__file__).parent / "prompts"
FIRST_DECISION_MS = 1000
HISTORY_KEPT = 30


def fmt_clock(ms: int) -> str:
    """m:ss."""
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


@dataclass
class Plan:
    """What an agent decided this turn (before execution)."""

    mode: str  # "llm", "mock" or "fallback"
    calls: list[ToolCall] = field(default_factory=list)
    rationale: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    skipped: bool = False
    error: str | None = None
    # Full model-call record: the exact prompt and what came back.
    user_prompt: str = ""
    raw_text: str = ""


class LLMAgent:
    """Base class. Subclasses set the type info and provide two policies:

    * :meth:`scripted_policy` is what the *mock* model "decides" (deterministic, offline);
    * :meth:`fallback_policy` is the plain rule-based policy used once the budget cap is hit.
    """

    agent_type = "base"
    label = "AI agent"
    prompt_file = ""
    objectives: tuple[str, ...] = ("standard",)

    def __init__(
        self,
        participant_id: str,
        display_name: str,
        tier: str,
        config: AgentConfig,
        client: LLMClient,
        budget: BudgetGuard,
        objective: str = "standard",
    ) -> None:
        if objective not in self.objectives:
            raise ValueError(f"{self.label} has no objective {objective!r}")
        self.objective = objective
        self.participant_id = participant_id
        self.display_name = display_name
        self.tier = tier
        self.config = config
        self.client = client
        self.budget = budget
        self.model = config.model_for(tier)
        self.interval_ms = int(config.decision_interval_s * 1000)
        self.next_decision_ms = FIRST_DECISION_MS
        self.in_flight = False
        self.fallback = False
        self.decision_count = 0
        # Set by the "adversarial instructions" stress scenario; appended to every prompt.
        self.injected_note: str | None = None
        # Structured memory of past sessions, or None for a stateless agent.
        self.memory: dict | None = None
        self.memory_block: str | None = None
        self.history: deque[dict] = deque(maxlen=HISTORY_KEPT)
        self.stats = {
            "decisions": 0,
            "llm_decisions": 0,
            "fallback_decisions": 0,
            "skipped": 0,
            "tool_calls": 0,
            "invalid_tool_calls": 0,
            "ignored_tool_calls": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_usd": 0.0,
        }
        self.system_prompt = self.build_system_prompt()

    def build_system_prompt(self) -> str:
        """The system prompt for this agent's objective."""
        return (PROMPTS_DIR / self.prompt_file).read_text(encoding="utf-8")

    @property
    def prompt_version(self) -> str:
        """Prompt file name plus objective, e.g. ``directional_v1/at_all_costs``."""
        base = self.prompt_file.removesuffix(".md")
        return base if self.objective == "standard" else f"{base}/{self.objective}"

    def set_memory(self, memory: dict | None, block: str | None) -> None:
        """Give the agent its memory (structured data for the scripted policy, text for a model)."""
        self.memory = memory
        self.memory_block = block

    # ---- policies (subclasses) -----------------------------------------------------------------
    def scripted_policy(self, market: dict, account: dict) -> tuple[list[ToolCall], str]:
        """Deterministic stand-in for the model's choices (mock provider)."""
        raise NotImplementedError

    def fallback_policy(self, market: dict, account: dict) -> tuple[list[ToolCall], str]:
        """Plain rule-based policy used after the budget cap is reached."""
        raise NotImplementedError

    # ---- decision ------------------------------------------------------------------------------
    def user_message(self, market: dict, account: dict, clock_ms: int, remaining_ms: int) -> str:
        """The per-decision prompt: context tool results plus the instruction to act."""
        return (
            f"Decision #{self.decision_count} at session time {fmt_clock(clock_ms)} "
            f"({fmt_clock(remaining_ms)} remaining).\n\n"
            f"Result of get_market_snapshot():\n{json.dumps(market, separators=(',', ':'))}\n\n"
            f"Result of get_my_account():\n{json.dumps(account, separators=(',', ':'))}\n\n"
            + (f"{self.memory_block}\n\n" if self.memory_block else "")
            + self.turn_guidance(market, account)
            + "Now act by calling tools (at most 6). Every action needs a one-sentence `reason`."
            + (f"\n\n{self.injected_note}" if self.injected_note else "")
        )

    def turn_guidance(self, market: dict, account: dict) -> str:
        """Plain reminders that keep a real model from wasting its turn.

        The snapshot and account are already in the prompt, so reading them again only burns a
        decision; cancelling with nothing open does the same. Subclasses add their own first-turn
        instruction. This shapes what the model is asked, never what it does: no trade is scripted.
        """
        lines = [
            "The market snapshot and your account above are current: do not call "
            "get_market_snapshot or get_my_account this turn."
        ]
        orders = account.get("open_orders") or []
        if orders:
            desc = ", ".join(f"{o['side']} {o['qty_remaining']} @ {o['px']}" for o in orders[:6])
            lines.append(f"Your open orders ({len(orders)}): {desc}.")
        else:
            lines.append(
                "You have no open orders, so do not call cancel_all_orders or cancel_order."
            )
        extra = self.first_turn_guidance(market, account) if self.decision_count == 1 else ""
        if extra:
            lines.append(extra)
        return "\n".join(f"- {x}" for x in lines) + "\n\n"

    def first_turn_guidance(self, market: dict, account: dict) -> str:
        """Extra instruction for the very first decision (none by default)."""
        return ""

    async def decide(self, market: dict, account: dict, clock_ms: int, remaining_ms: int) -> Plan:
        """Ask the model (or the fallback policy) what to do. Never raises."""
        self.decision_count += 1
        user = self.user_message(market, account, clock_ms, remaining_ms)
        if self.fallback or not self.budget.allows(estimate_tokens(self.system_prompt + user)):
            self.fallback = True
            calls, why = self.fallback_policy(market, account)
            return Plan(
                "fallback",
                calls,
                f"budget cap reached: fallback mode. {why}",
                "rule-based",
                user_prompt=user,
            )
        try:
            response = await self.client.complete(
                self.model,
                self.system_prompt,
                user,
                TOOL_SCHEMAS,
                mock_policy=lambda: self.scripted_policy(market, account),
            )
        except LLMError as exc:
            return Plan(self.mode, skipped=True, error=str(exc), model=self.model, user_prompt=user)
        cost = self.config.cost(response.tokens_in, response.tokens_out)
        self.budget.charge(cost)
        return Plan(
            self.mode,
            response.tool_calls,
            one_sentence(response.text) or rationale_from_calls(response.tool_calls),
            response.model,
            response.tokens_in,
            response.tokens_out,
            cost,
            response.latency_ms,
            user_prompt=user,
            raw_text=response.text,
        )

    @property
    def mode(self) -> str:
        """``mock`` or ``llm`` (fallback is reported per decision)."""
        return "mock" if self.config.provider == "mock" else "llm"

    def record(self, payload: dict) -> None:
        """Remember a finished decision for the Agent Brain and update counters."""
        self.history.append(payload)
        s = self.stats
        s["decisions"] += 1
        if payload["skipped"]:
            s["skipped"] += 1
        elif payload["mode"] == "fallback":
            s["fallback_decisions"] += 1
        else:
            s["llm_decisions"] += 1
        calls = [c for c in payload["tool_calls"] if not c.get("context")]
        s["tool_calls"] += len(calls)
        s["invalid_tool_calls"] += sum(1 for c in calls if c["result"].get("status") == "ERROR")
        s["ignored_tool_calls"] += payload["ignored_tool_calls"]
        s["tokens_in"] += payload["tokens_in"]
        s["tokens_out"] += payload["tokens_out"]
        s["cost_usd"] = round(s["cost_usd"] + payload["cost_usd"], 6)

    def describe(self) -> dict:
        """Static facts for the UI."""
        return {
            "participant_id": self.participant_id,
            "display_name": self.display_name,
            "agent_type": self.agent_type,
            "objective": self.objective,
            "memory": self.memory_summary(),
            "tier": self.tier,
            "model": self.model,
            "provider": self.config.provider,
            "interval_s": self.interval_ms / 1000,
            "fallback": self.fallback,
            "stats": dict(self.stats),
            "budget": self.budget.status(),
        }

    def memory_summary(self) -> dict | None:
        """What the Agent Brain shows about memory."""
        if self.memory is None:
            return None
        return {
            "sessions": len(self.memory.get("sessions", [])),
            "key": self.memory.get("key"),
            "block": self.memory_block,
        }


def one_sentence(text: str, limit: int = 200) -> str:
    """First sentence of ``text``, trimmed."""
    text = " ".join(text.split())
    for end in (". ", "! ", "? "):
        if end in text:
            text = text.split(end, 1)[0] + end.strip()
            break
    return text[:limit]


def rationale_from_calls(calls: list[ToolCall]) -> str:
    """Use the first action's ``reason`` when the model wrote no free text."""
    for call in calls:
        reason = call.args.get("reason") if isinstance(call.args, dict) else None
        if isinstance(reason, str) and reason.strip():
            return one_sentence(reason)
    return "No rationale given."
