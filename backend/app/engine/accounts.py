"""Participant accounts: cash, position, average-cost P&L and open-order exposure."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from app.engine.models import Order, ParticipantKind, RiskLimits, Side


@dataclass
class Account:
    """One participant's account.

    All money is in integer cents (1 tick = 1 cent per unit). ``cost_basis`` is the exact signed
    cost of the open position in cents (``avg_cost * position``), kept as a Fraction so P&L is
    exact.
    """

    participant_id: str
    display_name: str
    kind: ParticipantKind
    limits: RiskLimits
    starting_cash: int
    cash: int = 0
    position: int = 0
    cost_basis: Fraction = field(default_factory=Fraction)
    realised: Fraction = field(default_factory=Fraction)
    # Exposure of resting orders, maintained incrementally.
    open_buy_qty: int = 0
    open_sell_qty: int = 0
    open_notional: int = 0
    open_orders: dict[str, Order] = field(default_factory=dict)
    # Activity counters for stats.
    orders_submitted: int = 0
    orders_rejected: int = 0
    fills: int = 0
    volume: int = 0
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.cash == 0:
            self.cash = self.starting_cash

    # ---- P&L -----------------------------------------------------------------------------------
    @property
    def avg_cost(self) -> Fraction:
        """Average cost per unit of the open position, in ticks (0 when flat)."""
        return self.cost_basis / self.position if self.position else Fraction(0)

    def unrealised(self, mark: int | None) -> Fraction:
        """Unrealised P&L in cents: ``position * (mark - avg_cost)``."""
        if mark is None or self.position == 0:
            return Fraction(0)
        return self.position * mark - self.cost_basis

    def total_pnl(self, mark: int | None) -> Fraction:
        """Realised + unrealised P&L in cents."""
        return self.realised + self.unrealised(mark)

    def equity(self, mark: int | None) -> Fraction:
        """Cash plus the position valued at the mark, in cents."""
        return Fraction(self.cash) + (self.position * mark if mark is not None else self.cost_basis)

    def apply_fill(self, side: Side, price: int, qty: int) -> None:
        """Book a fill using average-cost accounting."""
        notional = price * qty
        self.cash += -notional if side is Side.BUY else notional
        self.fills += 1
        self.volume += qty
        dq = qty if side is Side.BUY else -qty
        if self.position == 0 or (self.position > 0) == (dq > 0):
            self.cost_basis += price * dq
            self.position += dq
            return
        sign = 1 if self.position > 0 else -1
        closing = min(abs(dq), abs(self.position))
        avg = self.avg_cost
        self.realised += (price - avg) * closing * sign
        self.cost_basis -= avg * closing * sign
        self.position -= closing * sign
        remainder = abs(dq) - closing
        if self.position == 0:
            self.cost_basis = Fraction(0)
        if remainder > 0:
            self.position = remainder * (1 if dq > 0 else -1)
            self.cost_basis = Fraction(price * self.position)

    # ---- open-order exposure -------------------------------------------------------------------
    def on_rest(self, order: Order) -> None:
        """An order of ours started resting on the book."""
        assert order.price_ticks is not None
        self.open_orders[order.order_id] = order
        self._adjust_open(order.side, order.price_ticks, order.remaining_qty)

    def on_resting_fill(self, order: Order, qty: int) -> None:
        """A resting order of ours was hit for ``qty``."""
        assert order.price_ticks is not None
        self._adjust_open(order.side, order.price_ticks, -qty)
        if order.remaining_qty == 0:
            self.open_orders.pop(order.order_id, None)

    def on_unrest(self, order: Order) -> None:
        """A resting order of ours left the book without filling (cancel)."""
        assert order.price_ticks is not None
        self._adjust_open(order.side, order.price_ticks, -order.remaining_qty)
        self.open_orders.pop(order.order_id, None)

    def _adjust_open(self, side: Side, price: int, qty: int) -> None:
        if side is Side.BUY:
            self.open_buy_qty += qty
        else:
            self.open_sell_qty += qty
        self.open_notional += price * qty

    # ---- serialisation -------------------------------------------------------------------------
    def snapshot(self, mark: int | None) -> dict:
        """Public view of this account (money in currency units, prices in currency)."""
        return {
            "participant_id": self.participant_id,
            "display_name": self.display_name,
            "kind": self.kind.value,
            "cash": float(self.cash) / 100,
            "position": self.position,
            "avg_cost": round(float(self.avg_cost) / 100, 4),
            "realised_pnl": round(float(self.realised) / 100, 2),
            "unrealised_pnl": round(float(self.unrealised(mark)) / 100, 2),
            "total_pnl": round(float(self.total_pnl(mark)) / 100, 2),
            "open_orders": [
                {
                    "order_id": o.order_id,
                    "side": o.side.value,
                    "price": o.price_ticks / 100 if o.price_ticks is not None else None,
                    "qty": o.qty,
                    "qty_remaining": o.remaining_qty,
                    "client_tag": o.client_tag,
                }
                for o in sorted(self.open_orders.values(), key=lambda o: o.seq)
            ],
            "limits": self.limits.to_dict(),
            "stats": {
                "orders_submitted": self.orders_submitted,
                "orders_rejected": self.orders_rejected,
                "fills": self.fills,
                "volume": self.volume,
            },
            "meta": self.meta,
        }
