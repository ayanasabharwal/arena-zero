"""Momentum trader: EMA crossover on the mid, trading with marketable limits."""

from __future__ import annotations

from app.bots.base import AccountSnapshot, Action, Bot, BotInfo, MarketSnapshot, PlaceOrder
from app.engine.models import OrderType, Side


class MomentumTrader(Bot):
    """Buys when the fast EMA crosses above the slow EMA (by more than ``threshold`` ticks) and
    sells on the opposite cross. Orders are marketable limits a few ticks through the touch."""

    info = BotInfo(
        type="momentum",
        label="Momentum trader",
        honest=True,
        defaults={
            "fast": 20,
            "slow": 80,
            "threshold": 0.5,
            "qty": 30,
            "aggression_ticks": 2,
            "inventory_cap": 0.8,
            "cooldown_ticks": 20,
            "max_orders_per_tick": 2,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.fast: float | None = None
        self.slow: float | None = None
        self.state = 0  # +1 long bias, -1 short bias, 0 none yet
        self.samples = 0
        self.last_trade_tick = -(10**9)

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Update the EMAs and trade on a confirmed cross."""
        price = market.ref
        a_fast = 2 / (self.params["fast"] + 1)
        a_slow = 2 / (self.params["slow"] + 1)
        self.fast = price if self.fast is None else self.fast + a_fast * (price - self.fast)
        self.slow = price if self.slow is None else self.slow + a_slow * (price - self.slow)
        self.samples += 1
        actions: list[Action] = self.cancel_older_than(me, market.ts_ms, 1000)[:1]
        if self.samples < self.params["slow"]:
            return actions
        diff = self.fast - self.slow
        signal = (
            1 if diff > self.params["threshold"] else -1 if diff < -self.params["threshold"] else 0
        )
        if signal == 0 or signal == self.state:
            return actions
        if market.tick - self.last_trade_tick < self.params["cooldown_ticks"]:
            return actions
        self.state = signal
        side = Side.BUY if signal > 0 else Side.SELL
        qty = min(self.params["qty"], self.room(me, side, self.params["inventory_cap"]))
        touch = market.best_ask if side is Side.BUY else market.best_bid
        if qty <= 0 or touch is None:
            return actions
        step = self.params["aggression_ticks"]
        price = touch + step if side is Side.BUY else touch - step
        self.last_trade_tick = market.tick
        actions.append(PlaceOrder(side, OrderType.LIMIT, qty, price, tag="ema-cross"))
        return actions
