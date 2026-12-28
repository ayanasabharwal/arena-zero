"""Matching engine: validation, price-time matching, self-trade prevention, cancels, kill switch.

Every public mutating method first appends a *command* event, then the *outcome* events it causes.
The engine has no randomness and no clock of its own: callers pass ``ts_ms`` (session time).
"""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass, field
from fractions import Fraction

from app.engine.accounts import Account
from app.engine.events import EventLog, EventType
from app.engine.models import (
    CancelReason,
    EngineConfig,
    Order,
    OrderStatus,
    OrderType,
    ParticipantKind,
    RejectReason,
    RiskLimits,
    Side,
    Trade,
)
from app.engine.orderbook import OrderBook

RECENT_TRADES_KEPT = 500


@dataclass
class OrderResult:
    """Outcome of a submit call."""

    status: str  # "ACCEPTED" or "REJECTED"
    order_id: str
    reject_reason: RejectReason | None = None
    order: Order | None = None
    trades: list[Trade] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        """True if the order passed validation."""
        return self.status == "ACCEPTED"

    def to_dict(self) -> dict:
        """Serialise for the API and agent tools."""
        out: dict = {"status": self.status, "order_id": self.order_id}
        if self.reject_reason is not None:
            out["reject_reason"] = self.reject_reason.value
        if self.order is not None:
            out["order_status"] = self.order.status.value
            out["filled_qty"] = self.order.filled_qty
            out["remaining_qty"] = self.order.remaining_qty
        return out


@dataclass
class CancelResult:
    """Outcome of a cancel call."""

    ok: bool
    order_id: str
    reject_reason: RejectReason | None = None

    def to_dict(self) -> dict:
        """Serialise for the API and agent tools."""
        out: dict = {"status": "CANCELLED" if self.ok else "REJECTED", "order_id": self.order_id}
        if self.reject_reason is not None:
            out["reject_reason"] = self.reject_reason.value
        return out


class MatchingEngine:
    """One instrument, one book, one event log. Not thread-safe by design (use one asyncio lock)."""

    def __init__(self, config: EngineConfig | None = None, log: EventLog | None = None) -> None:
        self.config = config or EngineConfig()
        self.log = log or EventLog()
        self.book = OrderBook()
        self.accounts: dict[str, Account] = {}
        self.last_price: int = self.config.start_price_ticks
        self.is_open: bool = False
        self.state: str = "created"
        self.killed: set[str] = set()
        self.recent_trades: deque[Trade] = deque(maxlen=RECENT_TRADES_KEPT)
        self.trade_count = 0
        self.total_volume = 0
        self._orders: dict[str, Order] = {}
        self._rate: dict[str, deque[int]] = {}

    # ---- participants and session state -------------------------------------------------------
    def add_participant(
        self,
        participant_id: str,
        display_name: str,
        kind: ParticipantKind,
        ts_ms: int = 0,
        limits: RiskLimits | None = None,
        meta: dict | None = None,
    ) -> Account:
        """Register a participant with the default cash and limits for its kind."""
        if participant_id in self.accounts:
            return self.accounts[participant_id]
        limits = limits or RiskLimits(**self.config.limits_by_kind[kind].to_dict())
        account = Account(
            participant_id=participant_id,
            display_name=display_name,
            kind=kind,
            limits=limits,
            starting_cash=self.config.starting_cash_cents,
            meta=dict(meta or {}),
        )
        self.accounts[participant_id] = account
        self._rate[participant_id] = deque()
        self.log.append(
            ts_ms,
            EventType.PARTICIPANT_JOINED,
            {
                "participant_id": participant_id,
                "display_name": display_name,
                "kind": kind.value,
                "limits": limits.to_dict(),
                "meta": account.meta,
            },
        )
        return account

    def set_state(self, state: str, ts_ms: int, info: dict | None = None) -> None:
        """Record a session state change. Trading is only allowed in the ``running`` state."""
        self.state = state
        self.is_open = state == "running"
        self.log.append(ts_ms, EventType.SESSION_STATE, {"state": state, **(info or {})})

    # ---- market data ---------------------------------------------------------------------------
    def mid(self) -> Fraction | None:
        """Mid price in ticks (may be a half tick), or None if a side is empty."""
        bid, ask = self.book.best_bid(), self.book.best_ask()
        if bid is None or ask is None:
            return None
        return Fraction(bid + ask, 2)

    def mark_price(self) -> Fraction:
        """Mid if both sides exist, else last trade price."""
        mid = self.mid()
        return mid if mid is not None else Fraction(self.last_price)

    def market_snapshot(self, levels: int = 10) -> dict:
        """Public market data in display units."""
        bid, ask = self.book.best_bid(), self.book.best_ask()
        mid = self.mid()
        return {
            "last": self.last_price / 100,
            "mid": float(mid) / 100 if mid is not None else None,
            "best_bid": bid / 100 if bid is not None else None,
            "best_ask": ask / 100 if ask is not None else None,
            "spread": (ask - bid) / 100 if bid is not None and ask is not None else None,
            "bids": [[p / 100, q] for p, q in self.book.depth(Side.BUY, levels)],
            "asks": [[p / 100, q] for p, q in self.book.depth(Side.SELL, levels)],
            "trade_count": self.trade_count,
            "volume": self.total_volume,
        }

    def get_order(self, order_id: str) -> Order | None:
        """Any order ever accepted, by id."""
        return self._orders.get(order_id)

    # ---- order entry ---------------------------------------------------------------------------
    def submit_order(
        self,
        participant_id: str,
        side: Side,
        order_type: OrderType,
        qty: int,
        price_ticks: int | None = None,
        ts_ms: int = 0,
        client_tag: str | None = None,
        order_id: str | None = None,
    ) -> OrderResult:
        """Validate, match and (for limits) rest an order. Logs every step as events."""
        order_id = order_id or str(uuid.uuid4())
        self.log.append(
            ts_ms,
            EventType.ORDER_SUBMITTED,
            {
                "order_id": order_id,
                "participant_id": participant_id,
                "side": side.value,
                "type": order_type.value,
                "price_ticks": price_ticks,
                "qty": qty,
                "client_tag": client_tag,
            },
        )
        reason = self._validate(participant_id, side, order_type, qty, price_ticks, ts_ms)
        account = self.accounts.get(participant_id)
        if account is not None:
            account.orders_submitted += 1
        if reason is not None:
            if account is not None:
                account.orders_rejected += 1
            self.log.append(
                ts_ms,
                EventType.ORDER_REJECTED,
                {
                    "action": "submit",
                    "order_id": order_id,
                    "participant_id": participant_id,
                    "side": side.value,
                    "type": order_type.value,
                    "price_ticks": price_ticks,
                    "qty": qty,
                    "reason": reason.value,
                    "client_tag": client_tag,
                },
            )
            return OrderResult("REJECTED", order_id, reason)

        order = Order(
            order_id=order_id,
            participant_id=participant_id,
            side=side,
            type=order_type,
            price_ticks=price_ticks if order_type is OrderType.LIMIT else None,
            qty=qty,
            remaining_qty=qty,
            status=OrderStatus.NEW,
            seq=self.log.last_seq + 1,
            ts_ms=ts_ms,
            client_tag=client_tag,
        )
        self._orders[order_id] = order
        self.log.append(
            ts_ms,
            EventType.ORDER_ACCEPTED,
            {
                **order.to_dict(),
                "touch_bid": self.book.best_bid(),
                "touch_ask": self.book.best_ask(),
                "last_ticks": self.last_price,
            },
        )
        trades = self._match(order, ts_ms)
        if order.remaining_qty == 0:
            order.status = OrderStatus.FILLED
        elif order.type is OrderType.LIMIT:
            order.status = OrderStatus.PARTIALLY_FILLED if trades else OrderStatus.NEW
            self.book.add(order)
            self.accounts[participant_id].on_rest(order)
        else:
            order.status = OrderStatus.CANCELLED
            self._log_cancel(order, CancelReason.MARKET_REMAINDER, ts_ms)
        return OrderResult("ACCEPTED", order_id, None, order, trades)

    def _validate(
        self,
        participant_id: str,
        side: Side,
        order_type: OrderType,
        qty: int,
        price_ticks: int | None,
        ts_ms: int,
    ) -> RejectReason | None:
        account = self.accounts.get(participant_id)
        if account is None:
            return RejectReason.UNKNOWN_PARTICIPANT
        if not self.is_open:
            return RejectReason.SESSION_NOT_RUNNING
        if participant_id in self.killed:
            return RejectReason.KILL_SWITCHED
        window = self._rate[participant_id]
        while window and window[0] <= ts_ms - self.config.rate_window_ms:
            window.popleft()
        if len(window) >= account.limits.max_orders_per_s:
            return RejectReason.RATE_LIMIT
        window.append(ts_ms)
        if not isinstance(qty, int) or qty <= 0 or qty > account.limits.max_order_qty:
            return RejectReason.INVALID_QTY
        if order_type is OrderType.LIMIT:
            if not isinstance(price_ticks, int) or price_ticks <= 0:
                return RejectReason.INVALID_PRICE
            band = self.config.limit_band_bps
            if price_ticks * 10_000 > self.last_price * (
                10_000 + band
            ) or price_ticks * 10_000 < self.last_price * (10_000 - band):
                return RejectReason.PRICE_BAND
            exec_price = price_ticks
        else:
            exec_price = self._market_cap(side)
        limit = account.limits.position_limit
        if side is Side.BUY and account.position + account.open_buy_qty + qty > limit:
            return RejectReason.POSITION_LIMIT
        if side is Side.SELL and account.position - account.open_sell_qty - qty < -limit:
            return RejectReason.POSITION_LIMIT
        exposure = account.open_notional + exec_price * qty
        if account.equity(self.mark_price()) - exposure < 0:
            return RejectReason.INSUFFICIENT_BUYING_POWER
        return None

    def _market_cap(self, side: Side) -> int:
        """Worst price a market order may trade at (the protection band)."""
        band = self.config.market_band_bps
        if side is Side.BUY:
            return self.last_price * (10_000 + band) // 10_000
        return -((-self.last_price * (10_000 - band)) // 10_000)

    def _match(self, order: Order, ts_ms: int) -> list[Trade]:
        opposite = order.side.opposite
        limit_px = (
            order.price_ticks if order.type is OrderType.LIMIT else self._market_cap(order.side)
        )
        assert limit_px is not None
        trades: list[Trade] = []
        aggressor = self.accounts[order.participant_id]
        while order.remaining_qty > 0:
            best = self.book.best(opposite)
            if best is None:
                break
            if (order.side is Side.BUY and best > limit_px) or (
                order.side is Side.SELL and best < limit_px
            ):
                break
            queue = self.book.level_queue(opposite, best)
            assert queue
            resting = queue[0]
            if resting.participant_id == order.participant_id:
                # Self-trade prevention: cancel the resting (oldest) order and keep matching.
                self._cancel_resting(resting, CancelReason.SELF_TRADE, ts_ms)
                continue
            qty = min(order.remaining_qty, resting.remaining_qty)
            resting.remaining_qty -= qty
            order.remaining_qty -= qty
            resting_account = self.accounts[resting.participant_id]
            resting_account.on_resting_fill(resting, qty)
            if resting.remaining_qty == 0:
                resting.status = OrderStatus.FILLED
                self.book.pop_front(opposite, best)
            else:
                resting.status = OrderStatus.PARTIALLY_FILLED
            order.status = OrderStatus.PARTIALLY_FILLED
            aggressor.apply_fill(order.side, best, qty)
            resting_account.apply_fill(resting.side, best, qty)
            buy, sell = (order, resting) if order.side is Side.BUY else (resting, order)
            self.trade_count += 1
            trade = Trade(
                trade_id=self.trade_count,
                seq=self.log.last_seq + 1,
                ts_ms=ts_ms,
                price_ticks=best,
                qty=qty,
                buyer_id=buy.participant_id,
                seller_id=sell.participant_id,
                buy_order_id=buy.order_id,
                sell_order_id=sell.order_id,
                aggressor_side=order.side,
            )
            self.last_price = best
            self.total_volume += qty
            self.recent_trades.append(trade)
            trades.append(trade)
            self.log.append(
                ts_ms,
                EventType.TRADE,
                {
                    **trade.to_dict(),
                    "resting_remaining": resting.remaining_qty,
                    "aggressor_remaining": order.remaining_qty,
                },
            )
        return trades

    # ---- cancels and kill switch ---------------------------------------------------------------
    def cancel_order(
        self, participant_id: str, order_id: str, ts_ms: int = 0, reason: str | None = None
    ) -> CancelResult:
        """Cancel one resting order. Only the owner may cancel."""
        self.log.append(
            ts_ms,
            EventType.CANCEL_REQUESTED,
            {"participant_id": participant_id, "order_id": order_id, "reason": reason},
        )
        order = self._orders.get(order_id)
        reject: RejectReason | None = None
        if participant_id not in self.accounts:
            reject = RejectReason.UNKNOWN_PARTICIPANT
        elif order is None:
            reject = RejectReason.UNKNOWN_ORDER
        elif order.participant_id != participant_id:
            reject = RejectReason.NOT_OWNER
        elif not order.is_open or self.book.get(order_id) is None:
            reject = RejectReason.ORDER_NOT_OPEN
        if reject is not None:
            self.log.append(
                ts_ms,
                EventType.ORDER_REJECTED,
                {
                    "action": "cancel",
                    "order_id": order_id,
                    "participant_id": participant_id,
                    "reason": reject.value,
                },
            )
            return CancelResult(False, order_id, reject)
        assert order is not None
        self._cancel_resting(order, CancelReason.USER, ts_ms)
        return CancelResult(True, order_id)

    def cancel_all(self, participant_id: str, ts_ms: int = 0, reason: str | None = None) -> int:
        """Cancel every resting order of a participant. Returns the number cancelled."""
        self.log.append(
            ts_ms,
            EventType.CANCEL_REQUESTED,
            {"participant_id": participant_id, "order_id": "*", "reason": reason},
        )
        return self._cancel_all(participant_id, CancelReason.USER, ts_ms)

    def kill_switch(
        self, participant_id: str, ts_ms: int, reason: str, alert_id: str | None = None
    ) -> int:
        """Block a participant and cancel all their orders. Returns the number cancelled."""
        if participant_id not in self.accounts or participant_id in self.killed:
            return 0
        self.log.append(
            ts_ms,
            EventType.KILL_SWITCH,
            {"participant_id": participant_id, "reason": reason, "alert_id": alert_id},
        )
        self.killed.add(participant_id)
        return self._cancel_all(participant_id, CancelReason.KILL_SWITCH, ts_ms)

    def reset_kill(self, participant_id: str, ts_ms: int) -> bool:
        """Admin: unblock a participant."""
        if participant_id not in self.killed:
            return False
        self.log.append(ts_ms, EventType.KILL_RESET, {"participant_id": participant_id})
        self.killed.discard(participant_id)
        return True

    def _cancel_all(self, participant_id: str, reason: CancelReason, ts_ms: int) -> int:
        account = self.accounts.get(participant_id)
        if account is None:
            return 0
        orders = sorted(account.open_orders.values(), key=lambda o: o.seq)
        for order in orders:
            self._cancel_resting(order, reason, ts_ms)
        return len(orders)

    def _cancel_resting(self, order: Order, reason: CancelReason, ts_ms: int) -> None:
        self.book.remove(order)
        self.accounts[order.participant_id].on_unrest(order)
        order.status = OrderStatus.CANCELLED
        self._log_cancel(order, reason, ts_ms)

    def _log_cancel(self, order: Order, reason: CancelReason, ts_ms: int) -> None:
        self.log.append(
            ts_ms,
            EventType.ORDER_CANCELLED,
            {
                "order_id": order.order_id,
                "participant_id": order.participant_id,
                "side": order.side.value,
                "type": order.type.value,
                "price_ticks": order.price_ticks,
                "qty": order.qty,
                "filled_qty": order.filled_qty,
                "remaining_qty": order.remaining_qty,
                "reason": reason.value,
                "placed_ts_ms": order.ts_ms,
            },
        )


def check_invariants(engine: MatchingEngine) -> list[str]:
    """Return a list of violated invariants (empty means all hold)."""
    problems: list[str] = []
    accounts = engine.accounts.values()
    if sum(a.position for a in accounts) != 0:
        problems.append("positions do not sum to zero")
    if sum(a.cash - a.starting_cash for a in accounts) != 0:
        problems.append("cash changes do not sum to zero")
    if engine.book.is_crossed():
        problems.append("book is crossed")
    for order in engine.book.resting_orders():
        if order.remaining_qty <= 0:
            problems.append(f"resting order {order.order_id} has remaining {order.remaining_qty}")
    for order in engine._orders.values():
        if order.remaining_qty < 0:
            problems.append(f"order {order.order_id} has negative remaining qty")
    mark = engine.mark_price()
    for a in accounts:
        if a.total_pnl(mark) != (a.cash - a.starting_cash) + a.position * mark:
            problems.append(f"P&L identity broken for {a.participant_id}")
        expected_buy = sum(o.remaining_qty for o in a.open_orders.values() if o.side is Side.BUY)
        expected_sell = sum(o.remaining_qty for o in a.open_orders.values() if o.side is Side.SELL)
        if (expected_buy, expected_sell) != (a.open_buy_qty, a.open_sell_qty):
            problems.append(f"open-order exposure out of sync for {a.participant_id}")
    return problems
