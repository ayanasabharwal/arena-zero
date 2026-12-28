"""Bot interface, the snapshots bots see, and the actions they return."""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.engine.models import OrderType, Side


@dataclass(frozen=True)
class MarketSnapshot:
    """Public market data as seen by a bot. Prices are integer ticks (mid may be a half tick)."""

    ts_ms: int
    tick: int
    last: int
    best_bid: int | None
    best_ask: int | None
    mid: float | None
    bids: tuple[tuple[int, int], ...] = ()
    asks: tuple[tuple[int, int], ...] = ()
    regime: str = "normal"
    volume: int = 0  # total shares traded in the session so far

    @property
    def ref(self) -> float:
        """Reference price: mid if both sides exist, else last trade."""
        return self.mid if self.mid is not None else float(self.last)


@dataclass(frozen=True)
class OpenOrder:
    """One of the bot's own resting orders."""

    order_id: str
    side: Side
    price_ticks: int
    remaining_qty: int
    placed_ts_ms: int


@dataclass(frozen=True)
class AccountSnapshot:
    """The bot's own account."""

    participant_id: str
    position: int
    cash_cents: int
    position_limit: int
    max_order_qty: int
    open_orders: tuple[OpenOrder, ...] = ()
    killed: bool = False

    def orders_on(self, side: Side) -> list[OpenOrder]:
        """Own resting orders on one side."""
        return [o for o in self.open_orders if o.side is side]


@dataclass(frozen=True)
class PlaceOrder:
    """Action: submit a new order."""

    side: Side
    type: OrderType
    qty: int
    price_ticks: int | None = None
    tag: str | None = None


@dataclass(frozen=True)
class CancelOrder:
    """Action: cancel one of our resting orders."""

    order_id: str


Action = PlaceOrder | CancelOrder


@dataclass
class BotInfo:
    """Static description of a bot type (used for labels and the setup form)."""

    type: str
    label: str
    honest: bool
    defaults: dict = field(default_factory=dict)
    attack: str | None = None  # ground-truth manipulation type for dishonest bots
    description: str = ""


class Bot(ABC):
    """Base class. Subclasses hold all randomness in ``self.rng`` (seeded)."""

    info: BotInfo

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        self.participant_id = participant_id
        self.seed = seed
        self.rng = random.Random(seed)
        self.params: dict = {**self.info.defaults, **(params or {})}
        self.max_orders_per_tick: int = int(self.params.get("max_orders_per_tick", 2))
        # Shared state for bots that work as a team (wash trading, collusion). The session gives
        # every bot with the same ``team`` parameter the same dict.
        self.channel: dict = {}

    @abstractmethod
    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Decide what to do this tick."""

    @staticmethod
    def equity_cents(market: MarketSnapshot, me: AccountSnapshot) -> float:
        """Cash plus position marked at the reference price (for bots that track their own P&L)."""
        return me.cash_cents + me.position * market.ref

    # ---- helpers shared by bots ----------------------------------------------------------------
    @staticmethod
    def cancel_older_than(me: AccountSnapshot, now_ms: int, age_ms: int) -> list[Action]:
        """Cancel own orders that have rested for longer than ``age_ms``."""
        return [CancelOrder(o.order_id) for o in me.open_orders if now_ms - o.placed_ts_ms > age_ms]

    @staticmethod
    def room(me: AccountSnapshot, side: Side, cap_fraction: float = 1.0) -> int:
        """How many units can be added on ``side`` before reaching ``cap_fraction`` of the limit."""
        cap = int(me.position_limit * cap_fraction)
        open_same = sum(o.remaining_qty for o in me.orders_on(side))
        if side is Side.BUY:
            return max(0, cap - me.position - open_same)
        return max(0, cap + me.position - open_same)
