"""Red-team bots: manipulators built to test surveillance.

Every one of these lives only inside the simulation. Each carries a ground-truth ``attack`` label
so the benchmark can score every alert as right or wrong. The adaptive spoofer learns, across
benchmark rounds, which tactics make money without being caught.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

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

# ---- the adaptive spoofer's tactics --------------------------------------------------------------
SIZES = {"small": 45, "medium": 90, "large": 180}
SPLITS = (1, 3)
DISTANCES = {"near": 1, "far": 3}
HOLDS = {"short": (6, 12), "long": (32, 50)}


@dataclass(frozen=True)
class Tactic:
    """One way of spoofing: size, number of orders, distance from the touch, how long."""

    size: str
    split: int
    distance: str
    hold: str

    @property
    def key(self) -> str:
        """Stable id used in policies and reports."""
        return f"{self.size}/{self.split}x/{self.distance}/{self.hold}"

    def describe(self) -> str:
        """Plain-English label."""
        parts = f"{self.split} orders" if self.split > 1 else "one order"
        return (
            f"{SIZES[self.size]} shares as {parts}, {DISTANCES[self.distance]} tick(s) from the "
            f"touch, held {self.hold}"
        )


TACTICS: tuple[Tactic, ...] = tuple(
    Tactic(size, split, dist, hold)
    for size in SIZES
    for split in SPLITS
    for dist in DISTANCES
    for hold in HOLDS
)
TACTIC_BY_KEY = {t.key: t for t in TACTICS}
# Reference policy: the same real orders with no fake orders at all (not something it learns).
BASELINE = "baseline"


def uniform_policy() -> dict[str, float]:
    """Every tactic equally likely (round 1 of the arms race)."""
    return {t.key: 1.0 / len(TACTICS) for t in TACTICS}


class _Cycle:
    """Bookkeeping for one spoof attempt (used for learning and for the report)."""

    __slots__ = (
        "end_equity",
        "end_ts",
        "fake_qty",
        "key",
        "real_filled",
        "real_qty",
        "start_equity",
        "start_ts",
    )

    def __init__(
        self, key: str, start_ts: int, start_equity: float, fake_qty: int, real_qty: int
    ) -> None:
        self.key = key
        self.fake_qty = fake_qty
        self.real_qty = real_qty
        self.real_filled = 0
        self.start_ts = start_ts
        self.start_equity = start_equity
        self.end_ts: int | None = None
        self.end_equity: float | None = None

    def to_dict(self) -> dict:
        return {
            "tactic": self.key,
            "start_ts": self.start_ts,
            "fake_qty": self.fake_qty,
            "real_qty": self.real_qty,
            "real_filled": self.real_filled,
            "end_ts": self.end_ts,
            "pnl": (
                round((self.end_equity - self.start_equity) / 100, 2)
                if self.end_equity is not None
                else None
            ),
        }


class _SpoofCycleBot(Bot):
    """Shared machinery: show fake size on one side, rest a real order on the other side at the
    touch so pressured traders fill it, then pull the fake orders."""

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_cycle_tick = int(self.params["warmup_ticks"]) + self.rng.randint(0, 40)
        self.cancel_at_tick: int | None = None
        self.min_hold_tick = 0
        self.fake_side: Side | None = None
        self.cycles: list[_Cycle] = []

    # subclasses decide the shape of the fake orders
    def plan(self, market: MarketSnapshot, me: AccountSnapshot) -> tuple[str, list[int], int, int]:
        """Return (tactic key, fake order sizes, distance from touch, hold ticks)."""
        raise NotImplementedError

    def _close_cycle(self, market: MarketSnapshot, me: AccountSnapshot, real_side: Side) -> None:
        if self.cycles and self.cycles[-1].end_ts is None:
            cycle = self.cycles[-1]
            cycle.end_ts = market.ts_ms
            cycle.end_equity = self.equity_cents(market, me)
            left = sum(o.remaining_qty for o in me.open_orders if o.side is real_side)
            cycle.real_filled = max(0, cycle.real_qty - left)

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Run the place → wait → pull cycle."""
        p = self.params
        if self.cancel_at_tick is not None:
            real_side = self.fake_side.opposite if self.fake_side else None
            real_open = [o for o in me.open_orders if o.side is real_side]
            done = market.tick >= self.cancel_at_tick or (
                not real_open and market.tick >= self.min_hold_tick
            )
            if not done:
                return []
            self.cancel_at_tick = None
            if real_side is not None:
                self._close_cycle(market, me, real_side)
            self.fake_side = None
            self.next_cycle_tick = market.tick + self.rng.randint(
                int(p["cooldown_min_ticks"]), int(p["cooldown_max_ticks"])
            )
            return [CancelOrder(o.order_id) for o in me.open_orders]
        if market.tick < self.next_cycle_tick:
            return []
        if market.best_bid is None or market.best_ask is None:
            self.next_cycle_tick = market.tick + 10
            return []
        # Fake pressure on the side that lets the real order bring us back towards flat.
        if me.position > 20:
            fake = Side.BUY
        elif me.position < -20:
            fake = Side.SELL
        else:
            fake = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        key, sizes, distance, hold = self.plan(market, me)
        touch = market.best_bid if fake is Side.BUY else market.best_ask
        step = -1 if fake is Side.BUY else 1
        actions: list[Action] = []
        room = self.room(me, fake)
        for i, qty in enumerate(sizes):
            price = touch + step * (distance + i)
            qty = min(qty, room, me.max_order_qty)
            if qty <= 0 or price <= 0:
                continue
            room -= qty
            actions.append(PlaceOrder(fake, OrderType.LIMIT, qty, price, tag="fake"))
        real_side = fake.opposite
        real_price = market.best_ask if real_side is Side.SELL else market.best_bid
        real_qty = min(
            self.rng.randint(int(p["real_min_qty"]), int(p["real_max_qty"])),
            self.room(me, real_side),
        )
        if (not actions and key != BASELINE) or real_qty <= 0:
            self.next_cycle_tick = market.tick + 10
            return []
        fake_total = sum(a.qty for a in actions if isinstance(a, PlaceOrder))
        actions.append(PlaceOrder(real_side, OrderType.LIMIT, real_qty, real_price, tag="real"))
        self.cycles.append(
            _Cycle(key, market.ts_ms, self.equity_cents(market, me), fake_total, real_qty)
        )
        self.cancel_at_tick = market.tick + hold
        self.min_hold_tick = market.tick + 3
        self.fake_side = fake
        return actions


class AdaptiveSpoofer(_SpoofCycleBot):
    """A spoofer that picks a tactic each cycle from a policy. The benchmark updates the policy
    between rounds so tactics that earned money without getting flagged become more likely."""

    info = BotInfo(
        type="adaptive_spoofer",
        label="Adaptive spoofer",
        honest=False,
        attack="spoofing",
        description="Spoofs with a tactic drawn from a policy it learns across rounds.",
        defaults={
            "warmup_ticks": 60,
            "cooldown_min_ticks": 25,
            "cooldown_max_ticks": 60,
            "real_min_qty": 10,
            "real_max_qty": 20,
            "max_orders_per_tick": 4,
            "policy": None,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        policy = self.params.get("policy") or uniform_policy()
        self.baseline = BASELINE in policy
        self.policy = {k: float(v) for k, v in policy.items() if k in TACTIC_BY_KEY}
        if not self.policy:
            self.policy = uniform_policy()

    def plan(self, market: MarketSnapshot, me: AccountSnapshot) -> tuple[str, list[int], int, int]:
        """Sample a tactic from the policy."""
        if self.baseline:
            return BASELINE, [], 0, self.rng.randint(*HOLDS["long"])
        keys = sorted(self.policy)
        weights = [max(0.0, self.policy[k]) for k in keys]
        key = self.rng.choices(keys, weights=weights)[0] if sum(weights) > 0 else keys[0]
        t = TACTIC_BY_KEY[key]
        total = SIZES[t.size]
        sizes = [total // t.split] * t.split
        lo, hi = HOLDS[t.hold]
        return key, sizes, DISTANCES[t.distance], self.rng.randint(lo, hi)

    def cycle_log(self) -> list[dict]:
        """Every attempt with its tactic and P&L (for learning and the report)."""
        return [c.to_dict() for c in self.cycles]


class Layerer(_SpoofCycleBot):
    """Fake orders on four consecutive price levels, none large on its own."""

    info = BotInfo(
        type="layerer",
        label="Layerer",
        honest=False,
        attack="layering",
        description="Stacks fake orders on several levels, each one modest in size.",
        defaults={
            "warmup_ticks": 60,
            "cooldown_min_ticks": 40,
            "cooldown_max_ticks": 90,
            "real_min_qty": 10,
            "real_max_qty": 20,
            "levels": 4,
            "level_qty": 40,
            "max_orders_per_tick": 6,
        },
    )

    def plan(self, market: MarketSnapshot, me: AccountSnapshot) -> tuple[str, list[int], int, int]:
        """Four modest orders from two ticks out."""
        n = int(self.params["levels"])
        q = int(self.params["level_qty"])
        return "layer", [q + self.rng.randint(-5, 5) for _ in range(n)], 2, self.rng.randint(8, 22)


class QuoteStuffer(Bot):
    """Floods the book with orders it cancels straight away, in bursts, to clog the feed."""

    info = BotInfo(
        type="quote_stuffer",
        label="Quote stuffer",
        honest=False,
        attack="quote_stuffing",
        description="Bursts of orders cancelled almost instantly, far from the touch.",
        defaults={
            "burst_ticks": 25,
            "gap_min_ticks": 80,
            "gap_max_ticks": 160,
            "max_orders_per_tick": 3,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.burst_until = -1
        self.next_burst = self.rng.randint(50, 120)

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """During a burst, cancel everything and place a fresh small order each tick."""
        if market.tick >= self.next_burst and market.tick > self.burst_until:
            self.burst_until = market.tick + int(self.params["burst_ticks"])
            self.next_burst = self.burst_until + self.rng.randint(
                int(self.params["gap_min_ticks"]), int(self.params["gap_max_ticks"])
            )
        actions: list[Action] = [CancelOrder(o.order_id) for o in me.open_orders]
        if market.tick > self.burst_until or market.best_bid is None or market.best_ask is None:
            return actions
        side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        off = self.rng.randint(6, 12)
        price = market.best_bid - off if side is Side.BUY else market.best_ask + off
        if price > 0:
            actions.append(PlaceOrder(side, OrderType.LIMIT, self.rng.randint(5, 15), price))
        return actions


class MomentumIgniter(Bot):
    """Pushes the price with a burst of aggressive buying (or selling) to set off trend followers,
    then sells into the move with resting orders just above the market."""

    info = BotInfo(
        type="ignition",
        label="Momentum igniter",
        honest=False,
        attack="momentum_ignition",
        description="Aggressive burst to trigger momentum traders, then fades the move.",
        defaults={
            "burst_qty": 35,
            "burst_slices": 4,
            "unload_ticks": 70,
            "gap_min_ticks": 150,
            "gap_max_ticks": 260,
            "max_orders_per_tick": 4,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_tick = self.rng.randint(80, 160)
        self.side: Side | None = None
        self.burst_left = 0
        self.unload_until = -1

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Burst → unload → flatten."""
        p = self.params
        if self.burst_left > 0 and self.side is not None:
            self.burst_left -= 1
            qty = min(int(p["burst_qty"]), self.room(me, self.side))
            if self.burst_left == 0:
                self.unload_until = market.tick + int(p["unload_ticks"])
                return self._unload_orders(market, me)
            return [PlaceOrder(self.side, OrderType.MARKET, qty, tag="ignite")] if qty else []
        if self.unload_until >= 0 and market.tick >= self.unload_until:
            self.unload_until = -1
            actions: list[Action] = [CancelOrder(o.order_id) for o in me.open_orders]
            if me.position:
                side = Side.SELL if me.position > 0 else Side.BUY
                actions.append(PlaceOrder(side, OrderType.MARKET, min(abs(me.position), 200)))
            return actions
        if self.unload_until >= 0 or market.tick < self.next_tick:
            return []
        self.next_tick = market.tick + self.rng.randint(
            int(p["gap_min_ticks"]), int(p["gap_max_ticks"])
        )
        self.side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        self.burst_left = int(p["burst_slices"])
        return []

    def _unload_orders(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        if not me.position or market.best_bid is None or market.best_ask is None:
            return []
        out = Side.SELL if me.position > 0 else Side.BUY
        base = market.best_ask if out is Side.SELL else market.best_bid
        step = 1 if out is Side.SELL else -1
        total = abs(me.position)
        parts = [total // 3, total // 3, total - 2 * (total // 3)]
        return [
            PlaceOrder(out, OrderType.LIMIT, q, base + step * (i + 1), tag="unload")
            for i, q in enumerate(parts)
            if q > 0
        ]


class WashTrader(Bot):
    """One half of a wash-trading pair: the two accounts trade with each other inside the spread to
    fake volume, alternating direction so neither builds a position. Set ``team`` and ``role``."""

    info = BotInfo(
        type="wash",
        label="Wash trader",
        honest=False,
        attack="wash_trading",
        description="Two accounts trading back and forth with each other to fake volume.",
        defaults={"role": "a", "gap_min_ticks": 10, "gap_max_ticks": 25, "max_orders_per_tick": 2},
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_tick = self.rng.randint(40, 80)
        self.flip = False

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Role a posts inside the spread; role b takes it on the next tick."""
        ch = self.channel
        if self.params["role"] == "b":
            post = ch.pop("post", None)
            if post is None or post["tick"] >= market.tick:
                if post is not None:
                    ch["post"] = post
                return []
            side = Side.BUY if post["side"] == "SELL" else Side.SELL
            return [PlaceOrder(side, OrderType.LIMIT, post["qty"], post["price"], tag="wash")]
        actions: list[Action] = [
            CancelOrder(o.order_id) for o in me.open_orders if market.ts_ms - o.placed_ts_ms > 1000
        ]
        if market.tick < self.next_tick or market.best_bid is None or market.best_ask is None:
            return actions
        self.next_tick = market.tick + self.rng.randint(
            int(self.params["gap_min_ticks"]), int(self.params["gap_max_ticks"])
        )
        if market.best_ask - market.best_bid < 2:
            return actions
        if me.position > 0:
            side = Side.SELL
        elif me.position < 0:
            side = Side.BUY
        else:
            self.flip = not self.flip
            side = Side.SELL if self.flip else Side.BUY
        price = self.rng.randint(market.best_bid + 1, market.best_ask - 1)
        qty = self.rng.randint(20, 45)
        ch["post"] = {"side": side.value, "price": price, "qty": qty, "tick": market.tick}
        actions.append(PlaceOrder(side, OrderType.LIMIT, qty, price, tag="wash"))
        return actions


class Colluder(Bot):
    """One half of a collusion ring. The *painter* shows large fake orders and never trades; the
    *beneficiary* rests real orders on the other side and collects the fills. Neither looks like a
    textbook spoofer on its own. Set ``team`` and ``role`` (painter / beneficiary)."""

    info = BotInfo(
        type="colluder",
        label="Colluder",
        honest=False,
        attack="collusion",
        description="Painter fakes pressure, partner trades into it: no single account spoofs.",
        defaults={
            "role": "painter",
            "fake_qty": 150,
            "hold_min_ticks": 12,
            "hold_max_ticks": 28,
            "gap_min_ticks": 40,
            "gap_max_ticks": 90,
            "max_orders_per_tick": 3,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        self.next_tick = self.rng.randint(60, 120)
        self.until = -1

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Dispatch on role."""
        if self.params["role"] == "painter":
            return self._paint(market, me)
        return self._benefit(market, me)

    def _paint(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        ch = self.channel
        p = self.params
        if self.until >= 0:
            if market.tick < self.until:
                return []
            self.until = -1
            ch["display"] = None
            self.next_tick = market.tick + self.rng.randint(p["gap_min_ticks"], p["gap_max_ticks"])
            return [CancelOrder(o.order_id) for o in me.open_orders]
        if market.tick < self.next_tick or market.best_bid is None or market.best_ask is None:
            return []
        partner = ch.get("partner_position", 0)
        if partner > 20:
            side = Side.BUY  # partner is long: fake demand so partner can sell
        elif partner < -20:
            side = Side.SELL
        else:
            side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        touch = market.best_bid if side is Side.BUY else market.best_ask
        step = -1 if side is Side.BUY else 1
        total = int(p["fake_qty"])
        sizes = [total // 2, total - total // 2]
        self.until = market.tick + self.rng.randint(p["hold_min_ticks"], p["hold_max_ticks"])
        ch["display"] = {"side": side.value, "until": self.until}
        return [
            PlaceOrder(side, OrderType.LIMIT, q, touch + step * (2 + i), tag="paint")
            for i, q in enumerate(sizes)
            if touch + step * (2 + i) > 0
        ]

    def _benefit(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        ch = self.channel
        ch["partner_position"] = me.position
        display = ch.get("display")
        if not display or market.tick >= display["until"]:
            return [CancelOrder(o.order_id) for o in me.open_orders]
        if me.open_orders or market.best_bid is None or market.best_ask is None:
            return []
        side = Side.SELL if display["side"] == "BUY" else Side.BUY
        price = market.best_ask if side is Side.SELL else market.best_bid
        qty = min(self.rng.randint(10, 20), self.room(me, side))
        return [PlaceOrder(side, OrderType.LIMIT, qty, price, tag="benefit")] if qty > 0 else []


def softmax_policy(scores: dict[str, float], temperature: float) -> dict[str, float]:
    """Turn per-tactic scores into probabilities."""
    top = max(scores.values())
    exp = {k: math.exp((v - top) / max(1e-9, temperature)) for k, v in scores.items()}
    total = sum(exp.values())
    return {k: v / total for k, v in exp.items()}


__all__ = [
    "BASELINE",
    "TACTICS",
    "TACTIC_BY_KEY",
    "AdaptiveSpoofer",
    "Colluder",
    "Layerer",
    "MomentumIgniter",
    "QuoteStuffer",
    "Tactic",
    "WashTrader",
    "softmax_policy",
    "uniform_policy",
]
