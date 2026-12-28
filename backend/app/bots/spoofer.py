"""The bad actor: places large orders away from the touch to fake pressure, trades small on the
other side, then cancels the large orders. Built to be caught by surveillance rule 1."""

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


class Spoofer(Bot):
    """State machine: IDLE → (place large spoof + small opposite trade) → HOLD → cancel → IDLE.

    Parameters are in ticks and session ticks (100 ms each by default)."""

    info = BotInfo(
        type="spoofer",
        label="Spoofer",
        honest=False,
        attack="spoofing",
        description="The classic spoofer: one large fake order, a real trade, then cancel.",
        defaults={
            "spoof_min_qty": 150,
            "spoof_max_qty": 250,
            "distance_min": 3,
            "distance_max": 4,
            "trade_min_qty": 4,
            "trade_max_qty": 10,
            "hold_min_ticks": 10,
            "hold_max_ticks": 25,
            "cooldown_min_ticks": 60,
            "cooldown_max_ticks": 120,
            "warmup_ticks": 50,
            "max_orders_per_tick": 3,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_cycle_tick = int(self.params["warmup_ticks"]) + self.rng.randint(
            0, int(self.params["cooldown_min_ticks"])
        )
        self.cancel_at_tick: int | None = None
        self.cycles = 0

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Run one step of the spoofing cycle."""
        p = self.params
        if self.cancel_at_tick is not None:
            if market.tick < self.cancel_at_tick:
                return []
            self.cancel_at_tick = None
            self.next_cycle_tick = market.tick + self.rng.randint(
                p["cooldown_min_ticks"], p["cooldown_max_ticks"]
            )
            return [CancelOrder(o.order_id) for o in me.open_orders]
        if market.tick < self.next_cycle_tick:
            return []
        # Spoof on one side and trade on the other. When we hold inventory, spoof the side whose
        # fake pressure lets the real trade bring us back towards flat.
        side = Side.BUY if me.position > 0 else Side.SELL
        if me.position == 0:
            side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        touch = market.best_bid if side is Side.BUY else market.best_ask
        opposite_touch = market.best_ask if side is Side.BUY else market.best_bid
        if touch is None or opposite_touch is None:
            self.next_cycle_tick = market.tick + 10
            return []
        distance = self.rng.randint(p["distance_min"], p["distance_max"])
        price = touch - distance if side is Side.BUY else touch + distance
        spoof_qty = min(self.rng.randint(p["spoof_min_qty"], p["spoof_max_qty"]), me.max_order_qty)
        spoof_qty = min(spoof_qty, self.room(me, side))
        trade_qty = min(
            self.rng.randint(p["trade_min_qty"], p["trade_max_qty"]),
            self.room(me, side.opposite),
        )
        if spoof_qty <= 0 or trade_qty <= 0 or price <= 0:
            self.next_cycle_tick = market.tick + 10
            return []
        self.cycles += 1
        self.cancel_at_tick = market.tick + self.rng.randint(
            p["hold_min_ticks"], p["hold_max_ticks"]
        )
        return [
            PlaceOrder(side, OrderType.LIMIT, spoof_qty, price, tag=f"spoof-{self.cycles}"),
            PlaceOrder(side.opposite, OrderType.MARKET, trade_qty, tag=f"spoof-{self.cycles}-real"),
        ]
