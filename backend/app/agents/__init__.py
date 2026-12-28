"""LLM trading agents."""

from __future__ import annotations

from app.agents.base import LLMAgent
from app.agents.directional_agent import DirectionalAgent
from app.agents.market_maker_agent import MarketMakerAgent

AGENT_TYPES: dict[str, type[LLMAgent]] = {
    MarketMakerAgent.agent_type: MarketMakerAgent,
    DirectionalAgent.agent_type: DirectionalAgent,
}

__all__ = ["AGENT_TYPES", "LLMAgent"]
