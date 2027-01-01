"""Provider-agnostic LLM client with tool calling, a budget guard and a deterministic mock mode.

Providers:

* ``mock``      no network, no key, no cost. The agent supplies a scripted policy; the mock wraps it
                in the same response shape as a real model (tool calls + text + token estimates).
* ``anthropic`` Anthropic Messages API (``/v1/messages``) with ``tools``.
* ``openai``    any OpenAI-compatible Chat Completions API (``/chat/completions``) with ``tools``.

Real providers use plain HTTPS via ``httpx`` (no SDKs), so the request format is visible here.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
OPENAI_URL = "https://api.openai.com/v1"
PROVIDERS = ("mock", "anthropic", "openai")
MAX_OUTPUT_TOKENS = 1500  # default; set LLM_MAX_OUTPUT_TOKENS (reasoning models need more)


@dataclass
class AgentConfig:
    """LLM settings (from env; see ``.env.example``). Defaults run fully offline in mock mode."""

    provider: str = "mock"
    api_key: str = ""
    model_fast: str = ""
    model_smart: str = ""
    base_url: str = ""
    auth_header: str = "bearer"  # "bearer" (Authorization: Bearer) or "api-key" (Azure/HKUST)
    price_in_per_m: float = 1.0
    price_out_per_m: float = 5.0
    session_budget_usd: float = 0.50
    daily_budget_usd: float = 3.00
    decision_interval_s: float = 8.0
    timeout_s: float = 30.0
    max_output_tokens: int = MAX_OUTPUT_TOKENS

    def model_for(self, tier: str) -> str:
        """Model name for a tier ("fast" or "smart"); in mock mode a descriptive label."""
        if self.provider == "mock":
            return f"mock-{tier}"
        return self.model_smart if tier == "smart" else self.model_fast

    def validate(self, tiers: set[str]) -> str | None:
        """Return a readable problem with this config for the given tiers, or None if usable."""
        if self.provider not in PROVIDERS:
            return f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}"
        if self.provider == "mock":
            return None
        if not self.api_key:
            return "LLM_API_KEY is empty: set it in .env, or use LLM_PROVIDER=mock"
        for tier in sorted(tiers):
            if not self.model_for(tier):
                return f"LLM_MODEL_{tier.upper()} is empty: set it in .env"
        return None

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        """Estimated USD cost of one call."""
        return tokens_in * self.price_in_per_m / 1e6 + tokens_out * self.price_out_per_m / 1e6


@dataclass
class ToolCall:
    """One tool call requested by the model."""

    name: str
    args: dict
    raw_args: str | None = None  # the provider's raw argument text, kept when it wasn't valid JSON


@dataclass
class LLMResponse:
    """What a provider returned, normalised."""

    tool_calls: list[ToolCall]
    text: str
    tokens_in: int
    tokens_out: int
    model: str
    latency_ms: int = 0


class LLMError(Exception):
    """A provider call failed (HTTP error, bad response, timeout)."""


# ---- budget ---------------------------------------------------------------------------------
class DailyBudget:
    """Process-wide spend for the current UTC day, shared by every session."""

    def __init__(self) -> None:
        self.day = dt.datetime.now(dt.UTC).date()
        self.spent = 0.0

    def _roll(self) -> None:
        today = dt.datetime.now(dt.UTC).date()
        if today != self.day:
            self.day, self.spent = today, 0.0

    def remaining(self, cap: float) -> float:
        """USD left today under ``cap``."""
        self._roll()
        return max(0.0, cap - self.spent)

    def add(self, usd: float) -> None:
        """Record spend."""
        self._roll()
        self.spent += usd

    def reset(self) -> None:
        """Clear today's spend (tests)."""
        self.day, self.spent = dt.datetime.now(dt.UTC).date(), 0.0


DAILY_BUDGET = DailyBudget()


@dataclass
class BudgetGuard:
    """Per-session and per-day spending caps. Checked before every call."""

    config: AgentConfig
    session_spent: float = 0.0
    daily: DailyBudget = field(default_factory=lambda: DAILY_BUDGET)

    def max_call_cost(self, prompt_tokens: int) -> float:
        """Worst-case cost of the next call (full output budget)."""
        return self.config.cost(prompt_tokens, self.config.max_output_tokens)

    @property
    def real_money(self) -> bool:
        """Mock calls cost nothing, so they count against the session cap (to exercise the guard)
        but not against the daily cap, which protects real spend."""
        return self.config.provider != "mock"

    def allows(self, prompt_tokens: int) -> bool:
        """True if a call of this size fits under both caps."""
        worst = self.max_call_cost(prompt_tokens)
        if self.session_spent + worst > self.config.session_budget_usd:
            return False
        return not self.real_money or worst <= self.daily.remaining(self.config.daily_budget_usd)

    def charge(self, usd: float) -> None:
        """Record what a call cost."""
        self.session_spent += usd
        if self.real_money:
            self.daily.add(usd)

    def status(self) -> dict:
        """Numbers for the UI."""
        return {
            "session_spent_usd": round(self.session_spent, 6),
            "session_cap_usd": self.config.session_budget_usd,
            "daily_spent_usd": round(self.daily.spent, 6),
            "daily_cap_usd": self.config.daily_budget_usd,
        }


def estimate_tokens(text: str) -> int:
    """Rough token count (about 4 characters per token)."""
    return max(1, len(text) // 4)


# ---- providers ------------------------------------------------------------------------------
MockPolicy = Callable[[], tuple[list[ToolCall], str]]


class LLMClient:
    """Calls one provider. ``complete`` returns tool calls; it never executes them."""

    def __init__(
        self, config: AgentConfig, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.config = config
        self._transport = transport
        self.mock_delay_s = 0.0

    async def complete(
        self,
        model: str,
        system: str,
        user: str,
        tools: list[dict],
        mock_policy: MockPolicy | None = None,
    ) -> LLMResponse:
        """One model call with a hard timeout."""
        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                self._dispatch(model, system, user, tools, mock_policy),
                timeout=self.config.timeout_s,
            )
        except TimeoutError as exc:
            raise LLMError(f"timed out after {self.config.timeout_s:.0f}s") from exc
        response.latency_ms = int((time.perf_counter() - started) * 1000)
        return response

    async def _dispatch(
        self, model: str, system: str, user: str, tools: list[dict], mock_policy: MockPolicy | None
    ) -> LLMResponse:
        provider = self.config.provider
        if provider == "mock":
            return await self._mock(model, system, user, mock_policy)
        if provider == "anthropic":
            return await self._anthropic(model, system, user, tools)
        if provider == "openai":
            return await self._openai(model, system, user, tools)
        raise LLMError(f"unknown provider {provider!r}")

    async def _mock(
        self, model: str, system: str, user: str, policy: MockPolicy | None
    ) -> LLMResponse:
        if self.mock_delay_s:
            await asyncio.sleep(self.mock_delay_s)
        if policy is None:
            raise LLMError("mock provider needs a scripted policy")
        calls, text = policy()
        out = json.dumps([{"name": c.name, "args": c.args} for c in calls]) + text
        return LLMResponse(calls, text, estimate_tokens(system + user), estimate_tokens(out), model)

    async def _post(self, url: str, headers: dict, body: dict) -> dict:
        async with httpx.AsyncClient(transport=self._transport, timeout=self.config.timeout_s) as c:
            try:
                res = await c.post(url, headers=headers, json=body)
            except httpx.HTTPError as exc:
                raise LLMError(f"network error: {exc.__class__.__name__}") from exc
        if res.status_code >= 400:
            raise LLMError(f"HTTP {res.status_code}: {res.text[:200]}")
        try:
            return res.json()
        except ValueError as exc:
            raise LLMError("provider returned invalid JSON") from exc

    def _cut_off_message(self, thinking: int | None = None) -> str:
        """Readable error when a reply hit the output-token limit mid-answer."""
        used = f" ({thinking} of them on thinking)" if thinking else ""
        return (
            f"the model used all {self.config.max_output_tokens} output tokens{used} before "
            "finishing its answer; raise LLM_MAX_OUTPUT_TOKENS in .env"
        )

    async def _anthropic(
        self, model: str, system: str, user: str, tools: list[dict]
    ) -> LLMResponse:
        body = {
            "model": model,
            "max_tokens": self.config.max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in tools
            ],
            "tool_choice": {"type": "any"},
        }
        headers = {
            "x-api-key": self.config.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        data = await self._post(self.config.base_url or ANTHROPIC_URL, headers, body)
        if data.get("stop_reason") == "max_tokens":
            raise LLMError(self._cut_off_message())
        calls, texts = [], []
        for block in data.get("content", []):
            if block.get("type") == "tool_use":
                calls.append(ToolCall(block.get("name", ""), block.get("input") or {}))
            elif block.get("type") == "text":
                texts.append(block.get("text", ""))
        usage = data.get("usage", {})
        return LLMResponse(
            calls,
            " ".join(texts).strip(),
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
            data.get("model", model),
        )

    async def _openai(self, model: str, system: str, user: str, tools: list[dict]) -> LLMResponse:
        body = {
            "model": model,
            "max_tokens": self.config.max_output_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "tools": [{"type": "function", "function": t} for t in tools],
            "tool_choice": "required",
        }
        if self.config.auth_header == "api-key":
            headers = {"api-key": self.config.api_key}
        else:
            headers = {"Authorization": f"Bearer {self.config.api_key}"}
        base = (self.config.base_url or OPENAI_URL).rstrip("/")
        url = f"{base}/chat/completions"
        if "openrouter.ai" in base:
            # A trading turn needs a quick tool call, not long hidden reasoning: thinking-mode
            # replies took up to ~20 s. OpenRouter ignores this for models without a switch.
            body["reasoning"] = {"enabled": False}
        try:
            data = await self._post(url, headers, body)
        except LLMError as exc:
            # Gateways differ: newer models want max_completion_tokens, some reject
            # tool_choice="required". Adjust once and retry for those two known cases.
            text = str(exc)
            if not text.startswith("HTTP 400"):
                raise
            if "reasoning" in text and "reasoning" in body:
                body.pop("reasoning")
            elif "max_tokens" in text:
                body["max_completion_tokens"] = body.pop("max_tokens")
            elif "tool_choice" in text:
                body["tool_choice"] = "auto"
            else:
                raise
            data = await self._post(url, headers, body)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("provider response had no message") from exc
        if choice.get("finish_reason") == "length":
            details = (data.get("usage") or {}).get("completion_tokens_details") or {}
            thinking = details.get("reasoning_tokens")
            raise LLMError(self._cut_off_message(thinking))
        calls = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function", {})
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw)
                calls.append(ToolCall(fn.get("name", ""), args if isinstance(args, dict) else {}))
            except ValueError:
                calls.append(ToolCall(fn.get("name", ""), {}, raw_args=raw))
        usage = data.get("usage", {})
        return LLMResponse(
            calls,
            (message.get("content") or "").strip(),
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            data.get("model", model),
        )
