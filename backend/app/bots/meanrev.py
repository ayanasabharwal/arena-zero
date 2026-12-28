"""Mean-reversion trader: fades moves beyond a rolling mean ± k standard deviations."""

from __future__ import annotations

import statistics
from collections import deque

from app.bots.base import AccountSnapshot, Action, Bot, BotInfo, MarketSnapshot, PlaceOrder
from app.engine.models import OrderType, Side


class MeanReversionTrader(Bot):
    """Keeps a rolling window of the mid. Above ``mean + k·std`` it offers at the ask; below
    ``mean - k·std`` it bids at the bid. At most one order rests at a time."""

    info = BotInfo(
        type="meanrev",
        label="Mean-reversion trader",
        honest=True,
        defaults={
            "window": 100,
            "k": 2.0,
            "qty": 20,
            "min_std": 1.0,
            "max_age_ms": 2000,
            "inventory_cap": 0.8,
            "max_orders_per_tick": 2,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.window: deque[float] = deque(maxlen=int(self.params["window"]))

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Fade extremes with passive limits."""
        self.window.append(market.ref)
        actions: list[Action] = self.cancel_older_than(me, market.ts_ms, self.params["max_age_ms"])
        if len(self.window) < self.window.maxlen or me.open_orders:
            return actions
        mean = statistics.fmean(self.window)
        std = max(statistics.pstdev(self.window), self.params["min_std"])
        z = (market.ref - mean) / std
        if z > self.params["k"] and market.best_ask is not None:
            side, price = Side.SELL, market.best_ask
        elif z < -self.params["k"] and market.best_bid is not None:
            side, price = Side.BUY, market.best_bid
        else:
            return actions
        qty = min(self.params["qty"], self.room(me, side, self.params["inventory_cap"]))
        if qty > 0:
            actions.append(PlaceOrder(side, OrderType.LIMIT, qty, price, tag=f"z={z:+.1f}"))
        return actions
