"""Hidden news participant: injects occasional one-sided bursts of market orders (news shocks)."""

from __future__ import annotations

from app.bots.base import AccountSnapshot, Action, Bot, BotInfo, MarketSnapshot, PlaceOrder
from app.engine.models import OrderType, Side

# Probability of a shock starting on any tick, by regime (100 ms ticks).
SHOCK_PROB = {"calm": 0.0, "normal": 0.0005, "volatile": 0.003}


class NewsShocks(Bot):
    """Not a player: it is hidden from the leaderboard and exempt from surveillance. Its orders go
    through the same engine and are logged, so replay is faithful."""

    info = BotInfo(
        type="news",
        label="News shocks",
        honest=True,
        defaults={
            "burst_min_orders": 3,
            "burst_max_orders": 6,
            "min_qty": 20,
            "max_qty": 60,
            "max_orders_per_tick": 1,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.remaining = 0
        self.side = Side.BUY
        self.shocks = 0

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Continue a burst, or start one with the regime's probability."""
        if self.remaining == 0:
            if self.rng.random() >= SHOCK_PROB.get(market.regime, 0.0):
                return []
            self.shocks += 1
            self.side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
            self.remaining = self.rng.randint(
                self.params["burst_min_orders"], self.params["burst_max_orders"]
            )
        self.remaining -= 1
        qty = self.rng.randint(self.params["min_qty"], self.params["max_qty"])
        return [PlaceOrder(self.side, OrderType.MARKET, qty, tag=f"news-shock-{self.shocks}")]
