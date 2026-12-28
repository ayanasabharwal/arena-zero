"""Noise trader: random small orders near the mid. Provides randomness and flow."""

from __future__ import annotations

from app.bots.base import AccountSnapshot, Action, Bot, BotInfo, MarketSnapshot, PlaceOrder
from app.engine.models import OrderType, Side

REGIME_SCALE = {"calm": (0.5, 0.5), "normal": (1.0, 1.0), "volatile": (1.5, 1.5)}


class NoiseTrader(Bot):
    """With probability ``p`` per tick, sends a limit order within ±``max_offset`` ticks of the mid
    (or, with probability ``market_share``, a small market order). Stale orders are cancelled.

    A slowly mean-reverting ``sentiment`` in [-1, 1] tilts the buy/sell mix, so the flow has gentle
    trends for the momentum and mean-reversion bots to react to."""

    info = BotInfo(
        type="noise",
        label="Noise trader",
        honest=True,
        defaults={
            "p": 0.3,
            "max_offset": 5,
            "min_qty": 1,
            "max_qty": 20,
            "market_share": 0.2,
            "max_age_ms": 5000,
            "inventory_cap": 0.8,
            "sentiment_decay": 0.995,
            "sentiment_vol": 0.06,
            "sentiment_tilt": 0.3,
            "max_orders_per_tick": 3,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.sentiment = 0.0

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Maybe trade, and tidy up old orders."""
        actions: list[Action] = self.cancel_older_than(me, market.ts_ms, self.params["max_age_ms"])
        actions = actions[:1]
        p_scale, q_scale = REGIME_SCALE.get(market.regime, (1.0, 1.0))
        shock = self.rng.gauss(0.0, self.params["sentiment_vol"] * q_scale)
        self.sentiment = max(
            -1.0, min(1.0, self.sentiment * self.params["sentiment_decay"] + shock)
        )
        if self.rng.random() >= self.params["p"] * p_scale:
            return actions
        buy_prob = 0.5 + self.params["sentiment_tilt"] * self.sentiment
        side = Side.BUY if self.rng.random() < buy_prob else Side.SELL
        qty = self.rng.randint(
            self.params["min_qty"], max(1, int(self.params["max_qty"] * q_scale))
        )
        qty = min(qty, self.room(me, side, self.params["inventory_cap"]), me.max_order_qty)
        if qty <= 0:
            return actions
        if self.rng.random() < self.params["market_share"]:
            actions.append(PlaceOrder(side, OrderType.MARKET, min(qty, 5)))
            return actions
        offset = self.rng.randint(-self.params["max_offset"], self.params["max_offset"])
        price = round(market.ref) + offset
        actions.append(PlaceOrder(side, OrderType.LIMIT, qty, max(1, price)))
        return actions
