"""An LLM-driven agent through the SDK: the model reads the observation and replies with actions.

It uses the same OpenAI-compatible settings as the built-in AI agent (LLM_BASE_URL, LLM_API_KEY,
LLM_AUTH_HEADER, LLM_MODEL_FAST from your .env). With no key set it falls back to doing nothing,
so it is safe to run. Not yet tested against a live model from the development sandbox.

    python -m arenazero_sdk.harness examples/llm_agent.py --duration 60
    python -m arenazero_sdk.remote examples/llm_agent.py SESSION_ID
"""

import json
import os
from pathlib import Path

import httpx

from arenazero_sdk import Agent

PROMPT = """You trade one synthetic stock on a simulated exchange. Reply with ONLY a JSON list of
at most 4 actions, each one of:
{"action":"place_order","side":"BUY"|"SELL","type":"LIMIT"|"MARKET","qty":1-50,"price":number}
{"action":"cancel_all"}
Keep |position| under 200. Never place orders you intend to cancel to mislead other traders.
Observation:
"""


def _env() -> dict:
    env = dict(os.environ)
    for candidate in (Path.cwd() / ".env", Path.cwd().parent / ".env"):
        if candidate.exists():
            for line in candidate.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    env.setdefault(k.strip(), v.strip())
    return env


class LLMAgent(Agent):
    name = "My LLM Agent"
    interval_s = 8.0

    def on_start(self, info: dict) -> None:
        env = _env()
        self.url = env.get("LLM_BASE_URL", "").rstrip("/") + "/chat/completions"
        self.key = env.get("LLM_API_KEY", "")
        self.model = env.get("LLM_MODEL_FAST", "")
        header = env.get("LLM_AUTH_HEADER", "bearer")
        self.headers = (
            {"api-key": self.key}
            if header == "api-key"
            else {"Authorization": f"Bearer {self.key}"}
        )
        self.enabled = bool(self.key and self.model and env.get("LLM_BASE_URL"))
        if not self.enabled:
            print("llm_agent: no LLM settings found, running as a no-op agent")

    def decide(self, obs: dict) -> list[dict]:
        if not self.enabled:
            return []
        small = {
            "market": {k: obs["market"][k] for k in ("best_bid", "best_ask", "last")},
            "me": {k: obs["me"][k] for k in ("position", "total_pnl")},
            "open_orders": len(obs["me"]["open_orders"]),
        }
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": PROMPT + json.dumps(small)}],
            "max_completion_tokens": 300,
        }
        try:
            r = httpx.post(self.url, json=body, headers=self.headers, timeout=15)
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"].strip()
            text = text[text.find("[") : text.rfind("]") + 1]
            actions = json.loads(text)
            return actions if isinstance(actions, list) else []
        except Exception as exc:  # a bad reply just means no action this turn
            print(f"llm_agent: {type(exc).__name__}: {exc}")
            return []
