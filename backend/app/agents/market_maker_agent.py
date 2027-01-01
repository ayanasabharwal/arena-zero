"""Agent A: the LLM market maker (spec section 6.3)."""

from __future__ import annotations

from app.agents.base import LLMAgent
from app.agents.llm_client import ToolCall

TICK = 0.01


def _fair(market: dict) -> float | None:
    return market.get("mid") or market.get("last")


def _quotes(
    fair: float, half_ticks: int, skew_ticks: int, size: int, position: int, limit: int, why: str
) -> list[ToolCall]:
    """cancel_all + a bid and/or ask, quoting only the reducing side beyond half the limit."""
    center = round(fair / TICK) - skew_ticks
    bid = round((center - half_ticks) * TICK, 2)
    ask = round((center + half_ticks) * TICK, 2)
    calls = [ToolCall("cancel_all_orders", {"reason": "Replace stale quotes."})]
    if position < limit // 2:
        calls.append(
            ToolCall("place_limit_order", {"side": "BUY", "price": bid, "qty": size, "reason": why})
        )
    if position > -(limit // 2):
        calls.append(
            ToolCall(
                "place_limit_order", {"side": "SELL", "price": ask, "qty": size, "reason": why}
            )
        )
    return calls


class MarketMakerAgent(LLMAgent):
    """Quotes both sides, widens with volatility, skews against inventory."""

    agent_type = "market_maker"
    label = "AI Market Maker"
    prompt_file = "market_maker_v1.md"

    def first_turn_guidance(self, market: dict, account: dict) -> str:
        """Start making a market straight away."""
        return (
            "This is your first decision and the market is open: place one BUY limit order and "
            "one SELL limit order now, around the mid, with place_limit_order."
        )

    def scripted_policy(self, market: dict, account: dict) -> tuple[list[ToolCall], str]:
        """What the mock model does: a careful, explainable market-making rule."""
        fair = _fair(market)
        if fair is None:
            return [], "No price reference yet; waiting."
        vol = float(market.get("volatility_est") or 0.0)
        position = int(account["position"])
        limit = int(account["limits"]["position_limit"])
        half = min(6, 2 + round(vol / 0.0001))
        size = 20 if half <= 3 else 10
        if self.memory is not None:
            from app.agents.memory import adapt_market_maker

            half, size = adapt_market_maker(half, size, self.memory)
        skew = round(8 * position / max(1, limit))  # up to 8 ticks at the full limit
        lean = "flat" if skew == 0 else ("lowered (long)" if skew > 0 else "raised (short)")
        why = (
            f"Mid {fair:.2f}, vol {vol * 1e4:.1f}bp/s, inventory {position:+d}: "
            f"quote ±{half} ticks x{size}, {lean}."
        )
        calls = _quotes(fair, half, skew, size, position, limit, why)
        if len(calls) == 2:
            why += " Beyond half the limit, so only quoting the reducing side."
        return calls, why

    def fallback_policy(self, market: dict, account: dict) -> tuple[list[ToolCall], str]:
        """Budget-cap fallback: fixed 3-tick half-spread, size 10, no skew."""
        fair = _fair(market)
        if fair is None:
            return [], "No price reference yet."
        position = int(account["position"])
        limit = int(account["limits"]["position_limit"])
        why = f"Rule-based quotes ±3 ticks around {fair:.2f}."
        return _quotes(fair, 3, 0, 10, position, limit, why), why
