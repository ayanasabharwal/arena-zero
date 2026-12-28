"""Execution algorithms: one honest trader working a large parent order.

Every strategy decides, at each slice, how much of the parent order *should* be done by now (its
target schedule) and sends a child order for the shortfall. Children are market orders except in
the passive strategy, which rests at the near touch and only crosses the spread at the deadline.

* ``immediate``: everything now, 500-share market orders as fast as the rate limit allows.
* ``twap``: equal amounts per unit of time.
* ``vwap``: in proportion to the market's expected volume over the horizon (a volume profile from
  a reference run of the same market without the executor: "historical" volume).
* ``pov``: a fixed share of the volume the market actually traded in the last slice.
* ``ac``: the Almgren-Chriss optimal trajectory, holdings x(t) = X·sinh(κ(T-t))/sinh(κT). The
  urgency κT sets how front-loaded it is (κT → 0 is TWAP).
* ``passive``: rest at the best bid (for a buy), re-pegged each slice; cross what's left at the end.
"""

from __future__ import annotations

import math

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

# "none" never trades: the reference run uses it so the market is identical up to the start.
STRATEGIES = ("immediate", "twap", "vwap", "pov", "ac", "passive", "none")


def ac_fraction_done(tau: float, urgency: float) -> float:
    """Share of the order done at normalised time tau ∈ [0, 1] on the Almgren-Chriss path."""
    tau = min(1.0, max(0.0, tau))
    if urgency < 1e-6:
        return tau
    return 1.0 - math.sinh(urgency * (1 - tau)) / math.sinh(urgency)


class Executor(Bot):
    """Works a parent order with one of the strategies above."""

    info = BotInfo(
        type="executor",
        label="Executor",
        honest=True,
        description="Works one large parent order with an execution algorithm.",
        defaults={
            "strategy": "twap",
            "side": "BUY",
            "total_qty": 1500,
            "start_s": 10,
            "horizon_s": 60,
            "slice_s": 2,
            "participation": 0.3,
            "urgency": 2.0,
            "profile": None,  # VWAP: expected market volume per slice
            "max_child": 500,
            "max_orders_per_tick": 3,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        p = self.params
        if p["strategy"] not in STRATEGIES:
            raise ValueError(f"strategy must be one of {', '.join(STRATEGIES)}")
        self.side = Side(p["side"])
        self.total = int(p["total_qty"])
        self.start_ms = int(p["start_s"] * 1000)
        self.end_ms = self.start_ms + int(p["horizon_s"] * 1000)
        self.slice_ms = int(p["slice_s"] * 1000)
        self.next_ms = self.start_ms
        self.last_volume: int | None = None
        self.sent_market = 0
        self.done_ms: int | None = None

    def executed(self, me: AccountSnapshot) -> int:
        """Shares done so far (the executor starts flat)."""
        return me.position if self.side is Side.BUY else -me.position

    def target(self, now: int, market: MarketSnapshot) -> int:
        """Shares that should be done by ``now``."""
        p = self.params
        tau = (now - self.start_ms) / max(1, self.end_ms - self.start_ms)
        s = p["strategy"]
        if s == "immediate":
            return self.total
        if s == "twap":
            return round(self.total * min(1.0, tau + self.slice_ms / (self.end_ms - self.start_ms)))
        if s == "vwap" and p["profile"]:
            prof = p["profile"]
            k = min(len(prof), int((now - self.start_ms) / self.slice_ms) + 1)
            return round(self.total * sum(prof[:k]) / max(1e-9, sum(prof)))
        if s == "vwap":
            return self.target_twap(tau)
        if s == "ac":
            ahead = tau + self.slice_ms / (self.end_ms - self.start_ms)
            return round(self.total * ac_fraction_done(ahead, float(p["urgency"])))
        return self.total  # passive / pov targets are handled in on_tick

    def target_twap(self, tau: float) -> int:
        return round(self.total * min(1.0, tau + self.slice_ms / (self.end_ms - self.start_ms)))

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """At each slice boundary, send the child order the strategy calls for."""
        now = market.ts_ms
        if self.params["strategy"] == "none":
            return []
        done = self.executed(me)
        if done >= self.total:
            if self.done_ms is None:
                self.done_ms = now
            return [CancelOrder(o.order_id) for o in me.open_orders]
        if now < self.next_ms:
            return []
        p = self.params
        s = p["strategy"]
        if s == "immediate":
            self.next_ms = now + 100
        else:
            self.next_ms = now + self.slice_ms
        left = self.total - done - sum(o.remaining_qty for o in me.open_orders)
        cap = int(p["max_child"])
        late = now >= self.end_ms
        if s == "passive" and not late:
            actions: list[Action] = [CancelOrder(o.order_id) for o in me.open_orders]
            touch = market.best_bid if self.side is Side.BUY else market.best_ask
            if touch is None:
                return actions
            qty = min(self.total - done, cap)
            actions.append(PlaceOrder(self.side, OrderType.LIMIT, qty, touch, tag="exec-passive"))
            return actions
        actions = [CancelOrder(o.order_id) for o in me.open_orders] if late else []
        if late:
            want = self.total - done  # deadline: finish with market orders
        elif s == "pov":
            vol = market.volume
            traded = 0 if self.last_volume is None else max(0, vol - self.last_volume)
            self.last_volume = vol
            want = min(left, round(float(p["participation"]) * traded))
        else:
            want = min(left, self.target(now, market) - done)
        if want <= 0:
            return actions
        qty = min(want, cap)
        actions.append(PlaceOrder(self.side, OrderType.MARKET, qty, tag=f"exec-{s}"))
        return actions
