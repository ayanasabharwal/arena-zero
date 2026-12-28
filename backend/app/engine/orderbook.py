"""Central limit order book: sorted integer price levels with FIFO queues."""

from __future__ import annotations

import bisect
from collections import deque

from app.engine.models import Order, Side


class OrderBook:
    """Holds resting LIMIT orders.

    Prices on each side are kept in an ascending list; the best bid is the last element of the bid
    list and the best ask is the first element of the ask list. Each level is a FIFO deque, which
    gives price-time priority.
    """

    def __init__(self) -> None:
        self._levels: dict[Side, dict[int, deque[Order]]] = {Side.BUY: {}, Side.SELL: {}}
        self._prices: dict[Side, list[int]] = {Side.BUY: [], Side.SELL: []}
        self._orders: dict[str, Order] = {}

    # ---- queries -------------------------------------------------------------------------------
    def best_bid(self) -> int | None:
        """Highest bid price in ticks, or None."""
        prices = self._prices[Side.BUY]
        return prices[-1] if prices else None

    def best_ask(self) -> int | None:
        """Lowest ask price in ticks, or None."""
        prices = self._prices[Side.SELL]
        return prices[0] if prices else None

    def best(self, side: Side) -> int | None:
        """Best price on ``side``."""
        return self.best_bid() if side is Side.BUY else self.best_ask()

    def get(self, order_id: str) -> Order | None:
        """A resting order by id."""
        return self._orders.get(order_id)

    def resting_orders(self) -> list[Order]:
        """All resting orders (any order)."""
        return list(self._orders.values())

    def __len__(self) -> int:
        return len(self._orders)

    def depth(self, side: Side, levels: int = 10) -> list[tuple[int, int]]:
        """Aggregated ``[(price_ticks, qty)]`` from best to worse, at most ``levels`` rows."""
        prices = self._prices[side]
        ordered = reversed(prices) if side is Side.BUY else iter(prices)
        out: list[tuple[int, int]] = []
        for price in ordered:
            out.append((price, sum(o.remaining_qty for o in self._levels[side][price])))
            if len(out) >= levels:
                break
        return out

    def level_queue(self, side: Side, price: int) -> deque[Order] | None:
        """The FIFO queue at a price, if it exists."""
        return self._levels[side].get(price)

    def is_crossed(self) -> bool:
        """True if best bid >= best ask (must never be true after matching)."""
        bid, ask = self.best_bid(), self.best_ask()
        return bid is not None and ask is not None and bid >= ask

    # ---- mutations -----------------------------------------------------------------------------
    def add(self, order: Order) -> None:
        """Rest an order at the back of its price level."""
        assert order.price_ticks is not None and order.remaining_qty > 0
        levels = self._levels[order.side]
        queue = levels.get(order.price_ticks)
        if queue is None:
            queue = deque()
            levels[order.price_ticks] = queue
            bisect.insort(self._prices[order.side], order.price_ticks)
        queue.append(order)
        self._orders[order.order_id] = order

    def remove(self, order: Order) -> None:
        """Remove a resting order from the book."""
        if self._orders.pop(order.order_id, None) is None:
            return
        assert order.price_ticks is not None
        queue = self._levels[order.side][order.price_ticks]
        if queue and queue[0] is order:
            queue.popleft()
        else:
            queue.remove(order)
        if not queue:
            self._drop_level(order.side, order.price_ticks)

    def pop_front(self, side: Side, price: int) -> None:
        """Remove the front order at a level (used after it is fully filled)."""
        queue = self._levels[side][price]
        order = queue.popleft()
        self._orders.pop(order.order_id, None)
        if not queue:
            self._drop_level(side, price)

    def _drop_level(self, side: Side, price: int) -> None:
        del self._levels[side][price]
        prices = self._prices[side]
        idx = bisect.bisect_left(prices, price)
        del prices[idx]
