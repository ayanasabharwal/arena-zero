"""Rule-based liquidity provider (market maker): two levels each side, skewed against inventory."""

from __future__ import annotations

from app.bots.base import (
    AccountSnapshot,
    Action,
    Bot,
    BotInfo,
    CancelOrder,
    MarketSnapshot,
    PlaceOrder,
)
from app.engine.models import OrderType, Side

REGIME_SPREAD = {"calm": 1.0, "normal": 1.0, "volatile": 2.0}


class LiquidityProvider(Bot):
    """Quotes ``half_spread`` ticks either side of fair value with size ``qty``, plus a second
    level ``level_gap`` ticks further out with twice the size. Quotes shift by up to
    ``skew_ticks`` against inventory. Requotes at most every ``requote_ticks`` and only changes
    levels that moved."""

    info = BotInfo(
        type="liquidity",
        label="Liquidity provider",
        honest=True,
        defaults={
            "half_spread": 2,
            "qty": 20,
            "level_gap": 3,
            "skew_ticks": 4,
            "requote_ticks": 3,
            "max_orders_per_tick": 6,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_quote_tick = self.rng.randint(0, int(self.params["requote_ticks"]))

    def desired_quotes(self, market: MarketSnapshot, me: AccountSnapshot) -> set[tuple]:
        """The (side, price, qty) quotes we want resting right now."""
        fair = market.ref
        widen = REGIME_SPREAD.get(market.regime, 1.0)
        half = max(1, round(self.params["half_spread"] * widen))
        skew = round(self.params["skew_ticks"] * me.position / max(1, me.position_limit))
        center = round(fair) - skew
        qty = int(self.params["qty"])
        gap = int(self.params["level_gap"])
        quotes: set[tuple] = set()
        if me.position < me.position_limit * 0.9:
            quotes.add((Side.BUY, center - half, qty))
            quotes.add((Side.BUY, center - half - gap, qty * 2))
        if me.position > -me.position_limit * 0.9:
            quotes.add((Side.SELL, center + half, qty))
            quotes.add((Side.SELL, center + half + gap, qty * 2))
        return {q for q in quotes if q[1] > 0}

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Refresh quotes when due, or immediately if a side has no quote at all."""
        have_bid = any(o.side is Side.BUY for o in me.open_orders)
        have_ask = any(o.side is Side.SELL for o in me.open_orders)
        if market.tick < self.next_quote_tick and have_bid and have_ask:
            return []
        self.next_quote_tick = market.tick + int(self.params["requote_ticks"])
        want = self.desired_quotes(market, me)
        actions: list[Action] = []
        kept: set[tuple] = set()
        for order in me.open_orders:
            key = (order.side, order.price_ticks)
            match = next((q for q in want if (q[0], q[1]) == key), None)
            if match is None or match in kept:
                actions.append(CancelOrder(order.order_id))
            else:
                kept.add(match)
        # Inner levels first, so a partial requote still keeps the touch quoted.
        # The full sort key keeps the order independent of set iteration (hash seed).
        missing = sorted(want - kept, key=lambda q: (abs(q[1] - market.ref), q[0].value, q[1]))
        for side, price, qty in missing:
            actions.append(PlaceOrder(side, OrderType.LIMIT, qty, price, tag="quote"))
        return actions
