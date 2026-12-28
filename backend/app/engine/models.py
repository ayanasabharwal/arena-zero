"""Core engine data types: enums, orders, trades and engine configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

TICK_SIZE = 0.01  # one tick = 0.01 currency units = 1 cent
CENTS_PER_UNIT = 100


class Side(StrEnum):
    """Order side."""

    BUY = "BUY"
    SELL = "SELL"

    @property
    def opposite(self) -> Side:
        """Return the other side."""
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(StrEnum):
    """Order type."""

    LIMIT = "LIMIT"
    MARKET = "MARKET"


class OrderStatus(StrEnum):
    """Order lifecycle status."""

    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class RejectReason(StrEnum):
    """Reason codes for rejected orders and cancels."""

    INVALID_QTY = "INVALID_QTY"
    INVALID_PRICE = "INVALID_PRICE"
    PRICE_BAND = "PRICE_BAND"
    INSUFFICIENT_BUYING_POWER = "INSUFFICIENT_BUYING_POWER"
    POSITION_LIMIT = "POSITION_LIMIT"
    KILL_SWITCHED = "KILL_SWITCHED"
    SESSION_NOT_RUNNING = "SESSION_NOT_RUNNING"
    RATE_LIMIT = "RATE_LIMIT"
    UNKNOWN_PARTICIPANT = "UNKNOWN_PARTICIPANT"
    UNKNOWN_ORDER = "UNKNOWN_ORDER"
    NOT_OWNER = "NOT_OWNER"
    ORDER_NOT_OPEN = "ORDER_NOT_OPEN"


class CancelReason(StrEnum):
    """Why an order left the book without filling."""

    USER = "USER"
    SELF_TRADE = "SELF_TRADE"
    MARKET_REMAINDER = "MARKET_REMAINDER"
    KILL_SWITCH = "KILL_SWITCH"
    SESSION_END = "SESSION_END"


class ParticipantKind(StrEnum):
    """Who a participant is. SYSTEM is the hidden news participant."""

    HUMAN = "human"
    BOT = "bot"
    LLM = "llm"
    SYSTEM = "system"
    AGENT = "agent"  # an outside agent connected through the agent gateway


@dataclass
class Order:
    """A single order. Prices are integer ticks."""

    order_id: str
    participant_id: str
    side: Side
    type: OrderType
    price_ticks: int | None
    qty: int
    remaining_qty: int
    status: OrderStatus
    seq: int
    ts_ms: int
    client_tag: str | None = None

    @property
    def filled_qty(self) -> int:
        """Quantity filled so far."""
        return self.qty - self.remaining_qty

    @property
    def is_open(self) -> bool:
        """True while the order can still trade."""
        return self.status in (OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED)

    def to_dict(self) -> dict:
        """Serialise for events and the API."""
        return {
            "order_id": self.order_id,
            "participant_id": self.participant_id,
            "side": self.side.value,
            "type": self.type.value,
            "price_ticks": self.price_ticks,
            "qty": self.qty,
            "remaining_qty": self.remaining_qty,
            "status": self.status.value,
            "seq": self.seq,
            "ts_ms": self.ts_ms,
            "client_tag": self.client_tag,
        }


@dataclass(frozen=True)
class Trade:
    """One fill between an aggressor and a resting order."""

    trade_id: int
    seq: int
    ts_ms: int
    price_ticks: int
    qty: int
    buyer_id: str
    seller_id: str
    buy_order_id: str
    sell_order_id: str
    aggressor_side: Side

    def to_dict(self) -> dict:
        """Serialise for events and the API."""
        return {
            "trade_id": self.trade_id,
            "seq": self.seq,
            "ts_ms": self.ts_ms,
            "price_ticks": self.price_ticks,
            "qty": self.qty,
            "buyer_id": self.buyer_id,
            "seller_id": self.seller_id,
            "buy_order_id": self.buy_order_id,
            "sell_order_id": self.sell_order_id,
            "aggressor_side": self.aggressor_side.value,
        }


@dataclass
class RiskLimits:
    """Per-participant limits."""

    position_limit: int = 1000
    max_order_qty: int = 500
    max_orders_per_s: int = 5

    def to_dict(self) -> dict:
        """Serialise for events and the API."""
        return {
            "position_limit": self.position_limit,
            "max_order_qty": self.max_order_qty,
            "max_orders_per_s": self.max_orders_per_s,
        }


@dataclass
class EngineConfig:
    """Exchange-wide parameters (spec section 4 defaults)."""

    start_price_ticks: int = 10_000
    starting_cash_cents: int = 1_000_000 * CENTS_PER_UNIT
    market_band_bps: int = 500  # market order protection band: ±5% from last
    limit_band_bps: int = 2000  # limit price band: ±20% from last
    default_max_order_qty: int = 500
    rate_window_ms: int = 1000
    limits_by_kind: dict[ParticipantKind, RiskLimits] = field(
        default_factory=lambda: {
            ParticipantKind.HUMAN: RiskLimits(1000, 500, 5),
            ParticipantKind.LLM: RiskLimits(1000, 500, 5),
            ParticipantKind.BOT: RiskLimits(1000, 500, 20),
            ParticipantKind.AGENT: RiskLimits(1000, 500, 10),
            # The hidden news participant injects shocks; exempt from position and rate limits.
            ParticipantKind.SYSTEM: RiskLimits(10**9, 500, 10**6),
        }
    )

    def to_dict(self) -> dict:
        """Serialise for the session config event."""
        return {
            "start_price_ticks": self.start_price_ticks,
            "starting_cash_cents": self.starting_cash_cents,
            "market_band_bps": self.market_band_bps,
            "limit_band_bps": self.limit_band_bps,
            "default_max_order_qty": self.default_max_order_qty,
            "rate_window_ms": self.rate_window_ms,
            "limits_by_kind": {k.value: v.to_dict() for k, v in self.limits_by_kind.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> EngineConfig:
        """Inverse of :meth:`to_dict`."""
        limits = {
            ParticipantKind(k): RiskLimits(**v) for k, v in data.get("limits_by_kind", {}).items()
        }
        cfg = cls(
            start_price_ticks=data["start_price_ticks"],
            starting_cash_cents=data["starting_cash_cents"],
            market_band_bps=data["market_band_bps"],
            limit_band_bps=data["limit_band_bps"],
            default_max_order_qty=data["default_max_order_qty"],
            rate_window_ms=data["rate_window_ms"],
        )
        if limits:
            cfg.limits_by_kind = limits
        return cfg


def ticks_to_price(ticks: int | None) -> float | None:
    """Convert integer ticks to a display price."""
    return None if ticks is None else round(ticks * TICK_SIZE, 2)


def price_to_ticks(price: float) -> int | None:
    """Convert a price to ticks. Returns None if the price is not on the 0.01 grid."""
    scaled = round(price * 100, 6)
    if abs(scaled - round(scaled)) > 1e-6:
        return None
    return round(scaled)
