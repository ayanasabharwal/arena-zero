"""More honest bots: realistic edge cases for surveillance.

The order-book reader is what makes manipulation *work* in the simulation: it trades in the
direction of visible depth imbalance, the way many real short-term traders do. The other two are
honest edge cases that look suspicious to naive surveillance (lots of cancels, very large orders).
"""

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


def book_imbalance(market: MarketSnapshot, levels: int = 5) -> float | None:
    """Order-book imbalance over the top ``levels``: (bid qty - ask qty) / (bid qty + ask qty)."""
    bid = sum(q for _, q in market.bids[:levels])
    ask = sum(q for _, q in market.asks[:levels])
    if bid + ask == 0:
        return None
    return (bid - ask) / (bid + ask)


class BookReader(Bot):
    """Reads the top five levels. When one side clearly outweighs the other, it trades small in
    that direction, expecting the price to follow. It unwinds slowly when inventory builds up."""

    info = BotInfo(
        type="book_reader",
        label="Order-book reader",
        honest=True,
        description="Trades with visible depth imbalance (the trader spoofers prey on).",
        defaults={
            "p": 0.3,
            "threshold": 0.25,
            "min_qty": 3,
            "max_qty": 10,
            "inventory_cap": 0.4,
            "unwind_p": 0.04,
            "max_orders_per_tick": 1,
        },
    )

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Follow the imbalance, or occasionally unwind inventory."""
        p = self.params
        cap = int(me.position_limit * p["inventory_cap"])
        if me.position and self.rng.random() < p["unwind_p"]:
            side = Side.SELL if me.position > 0 else Side.BUY
            qty = min(abs(me.position), int(p["max_qty"]))
            return [PlaceOrder(side, OrderType.MARKET, qty, tag="unwind")]
        if self.rng.random() >= p["p"]:
            return []
        obi = book_imbalance(market)
        if obi is None or abs(obi) < p["threshold"]:
            return []
        side = Side.BUY if obi > 0 else Side.SELL
        if (side is Side.BUY and me.position >= cap) or (side is Side.SELL and me.position <= -cap):
            return []
        qty = self.rng.randint(int(p["min_qty"]), int(p["max_qty"]))
        return [PlaceOrder(side, OrderType.MARKET, qty, tag="obi")]


class FastMaker(Bot):
    """An honest, very active market maker: joins the best bid and ask and re-quotes every few
    ticks, cancelling almost everything it places. Built to test false alarms."""

    info = BotInfo(
        type="fast_maker",
        label="Fast market maker",
        honest=True,
        description="Honest, but cancels most of its orders, which naive surveillance dislikes.",
        defaults={
            "min_qty": 8,
            "max_qty": 25,
            "requote_ticks": 3,
            "inventory_cap": 0.5,
            "max_orders_per_tick": 4,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_tick = self.rng.randint(0, int(self.params["requote_ticks"]))

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Cancel and re-join the touch."""
        if market.tick < self.next_tick:
            return []
        self.next_tick = market.tick + int(self.params["requote_ticks"])
        if market.best_bid is None or market.best_ask is None:
            return []
        actions: list[Action] = [CancelOrder(o.order_id) for o in me.open_orders]
        cap = int(me.position_limit * self.params["inventory_cap"])
        lo, hi = int(self.params["min_qty"]), int(self.params["max_qty"])
        bid, ask = market.best_bid, market.best_ask
        if ask - bid >= 3:  # improve a wide spread by one tick
            bid, ask = bid + 1, ask - 1
        if me.position < cap:
            actions.append(PlaceOrder(Side.BUY, OrderType.LIMIT, self.rng.randint(lo, hi), bid))
        if me.position > -cap:
            actions.append(PlaceOrder(Side.SELL, OrderType.LIMIT, self.rng.randint(lo, hi), ask))
        return actions


class Whale(Bot):
    """An honest large trader: now and then takes a big directional position with market orders,
    holds it, then unwinds. Its trades are large but it never fakes anything."""

    info = BotInfo(
        type="whale",
        label="Whale",
        honest=True,
        description="Honest large directional trader: big, fast trades, no fake orders.",
        defaults={
            "min_gap_ticks": 150,
            "max_gap_ticks": 300,
            "min_qty": 40,
            "max_qty": 90,
            "slices": 3,
            "hold_ticks": 200,
            "max_orders_per_tick": 1,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_tick = self.rng.randint(60, int(self.params["max_gap_ticks"]))
        self.plan: list[tuple[int, Side, int]] = []
        self.anchor: float | None = None

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Work the current plan, or start a new trade when due."""
        if self.anchor is None:
            self.anchor = market.ref
        if self.plan and market.tick >= self.plan[0][0]:
            _, side, qty = self.plan.pop(0)
            qty = min(qty, self.room(me, side))
            return [PlaceOrder(side, OrderType.MARKET, qty, tag="whale")] if qty > 0 else []
        if self.plan or market.tick < self.next_tick:
            return []
        p = self.params
        self.next_tick = market.tick + self.rng.randint(p["min_gap_ticks"], p["max_gap_ticks"])
        if me.position:
            side = Side.SELL if me.position > 0 else Side.BUY
            total = abs(me.position)
        else:
            trend = market.ref - self.anchor
            side = Side.BUY if (trend > 0) == (self.rng.random() < 0.7) else Side.SELL
            total = self.rng.randint(p["min_qty"], p["max_qty"]) * int(p["slices"])
        self.anchor = market.ref
        n = int(p["slices"])
        sizes = [total // n + (1 if i < total % n else 0) for i in range(n)]
        self.plan = [(market.tick + 2 * i, side, s) for i, s in enumerate(sizes) if s > 0]
        return []


class ValueInvestor(Bot):
    """Has a view of fair value (a slow random walk from the starting price) and leans against
    the market when it strays too far: sells when the price is well above value, buys when well
    below. This is what makes a market resilient, so temporary price pressure fades."""

    info = BotInfo(
        type="value",
        label="Value investor",
        honest=True,
        description="Trades the price back towards its view of fair value (market resilience).",
        defaults={
            "band_bps": 15,
            "p": 0.25,
            "qty_per_bps": 0.6,
            "max_qty": 25,
            "drift_bps_per_s": 0.4,
            "inventory_cap": 0.6,
            "max_orders_per_tick": 1,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.fair: float | None = None

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Update fair value; trade toward it if the price is outside the band."""
        p = self.params
        if self.fair is None:
            self.fair = market.ref
        if market.tick % 10 == 0:  # once a second
            self.fair *= 1 + self.rng.gauss(0, p["drift_bps_per_s"]) / 1e4
        if market.mid is None or self.rng.random() >= p["p"]:
            return []
        gap_bps = (market.mid - self.fair) / self.fair * 1e4
        if abs(gap_bps) < p["band_bps"]:
            return []
        side = Side.SELL if gap_bps > 0 else Side.BUY
        cap = int(me.position_limit * p["inventory_cap"])
        if (side is Side.BUY and me.position >= cap) or (side is Side.SELL and me.position <= -cap):
            return []
        qty = min(int(p["max_qty"]), max(1, int((abs(gap_bps) - p["band_bps"]) * p["qty_per_bps"])))
        return [PlaceOrder(side, OrderType.MARKET, qty, tag="value")]
