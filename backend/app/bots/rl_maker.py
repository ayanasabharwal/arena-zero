"""A reinforcement-learning market maker: tabular Q-learning.

Every second it looks at a small description of the market (its inventory, the spread, which side
of the book is heavier, which way the price has been moving), picks one of six ways to quote, and
learns from the change in its marked-to-market P&L minus a charge for holding inventory.

This is deliberately small: 135 states x 6 actions, trained in a minute on a laptop with no
deep-learning library. Neural-network methods (PPO, DQN) would need one and are not included.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.bots.base import (
    AccountSnapshot,
    Action,
    Bot,
    BotInfo,
    CancelOrder,
    MarketSnapshot,
    PlaceOrder,
)
from app.bots.honest_extra import book_imbalance
from app.engine.models import OrderType, Side

ACTIONS = (
    "pull quotes",
    "join both sides",
    "improve both sides",
    "lean to sell",
    "lean to buy",
    "quote wide",
)
INV_EDGES = (-150, -50, 50, 150)
INV_LABELS = ("short 150+", "short 50-150", "near flat", "long 50-150", "long 150+")
N_STATES = 5 * 3 * 3 * 3
DEFAULT_TABLE_PATH = Path(__file__).with_name("rl_qtable_default.json")
LATEST_TABLE_PATH = Path(__file__).resolve().parents[2] / "data" / "lab" / "rl_table_latest.json"

# Tables shared between training episodes, looked up by name (keeps big tables out of the
# session config that is written to every event log).
TABLES: dict[str, list[list[float]]] = {}


def empty_table() -> list[list[float]]:
    return [[0.0] * len(ACTIONS) for _ in range(N_STATES)]


def load_default_table() -> list[list[float]]:
    """The newest table trained in the Lab, else the one shipped with the code."""
    for path in (LATEST_TABLE_PATH, DEFAULT_TABLE_PATH):
        if path.exists():
            return json.loads(path.read_text())["q"]
    return empty_table()


def state_index(inv: int, spread: int, obi: float | None, trend: float) -> int:
    i = sum(inv >= e for e in INV_EDGES)  # 0..4
    s = 0 if spread <= 1 else 1 if spread == 2 else 2
    b = 1 if obi is None or abs(obi) < 0.2 else (2 if obi > 0 else 0)
    t = 1 if abs(trend) < 1 else (2 if trend > 0 else 0)  # ticks over 5 s
    return ((i * 3 + s) * 3 + b) * 3 + t


def describe_state(idx: int) -> dict:
    t = idx % 3
    b = (idx // 3) % 3
    s = (idx // 9) % 3
    i = idx // 27
    return {
        "inventory": INV_LABELS[i],
        "spread": ("1 tick", "2 ticks", "3+ ticks")[s],
        "book": ("more selling", "balanced", "more buying")[b],
        "trend": ("falling", "flat", "rising")[t],
    }


class RLMaker(Bot):
    """Q-learning market maker. ``table`` names a shared table in TABLES (training); without one it
    uses the shipped, already-trained table and does not learn."""

    info = BotInfo(
        type="rl_maker",
        label="RL market maker",
        honest=True,
        description="Q-learning market maker: learned which way to quote from experience.",
        defaults={
            "table": None,
            "learn": False,
            "epsilon": 0.0,
            "alpha": 0.1,
            "gamma": 0.9,
            "qty": 10,
            "inventory_penalty": 0.002,
            "every_ticks": 10,
            "max_orders_per_tick": 4,
        },
    )

    def __init__(self, participant_id: str, seed: int, params: dict | None = None) -> None:
        super().__init__(participant_id, seed, params)
        name = self.params.get("table")
        if name:
            self.q = TABLES.setdefault(name, empty_table())
        else:
            self.q = load_default_table()
        self.learn = bool(self.params["learn"])
        self.prev: tuple[int, int, float] | None = None  # (state, action, equity)
        self.mids: list[float] = []
        self.rewards: list[float] = []
        self.action_counts = [0] * len(ACTIONS)

    def _greedy(self, s: int) -> int:
        row = self.q[s]
        best = max(row)
        return min(i for i, v in enumerate(row) if v == best)

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        """Once a second: learn from the last step, then choose how to quote."""
        p = self.params
        if market.tick % int(p["every_ticks"]):
            return []
        if market.mid is not None:
            self.mids.append(market.mid)
        if market.best_bid is None or market.best_ask is None:
            return [CancelOrder(o.order_id) for o in me.open_orders]
        trend = self.mids[-1] - self.mids[-6] if len(self.mids) >= 6 else 0.0
        s = state_index(
            me.position, market.best_ask - market.best_bid, book_imbalance(market), trend
        )
        equity = self.equity_cents(market, me) / 100
        if self.prev is not None:
            ps, pa, peq = self.prev
            r = (equity - peq) - float(p["inventory_penalty"]) * abs(me.position)
            self.rewards.append(r)
            if self.learn:
                target = r + float(p["gamma"]) * max(self.q[s])
                self.q[ps][pa] += float(p["alpha"]) * (target - self.q[ps][pa])
        if self.learn and self.rng.random() < float(p["epsilon"]):
            a = self.rng.randrange(len(ACTIONS))
        else:
            a = self._greedy(s)
        self.action_counts[a] += 1
        self.prev = (s, a, equity)
        return [*[CancelOrder(o.order_id) for o in me.open_orders], *self._quotes(a, market, me)]

    def _quotes(self, a: int, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        bid, ask = market.best_bid, market.best_ask
        assert bid is not None and ask is not None
        qty = int(self.params["qty"])
        if a == 0:
            return []
        if a == 1:
            b, k = bid, ask
        elif a == 2:
            b, k = (bid + 1, ask - 1) if ask - bid >= 3 else (bid, ask)
        elif a == 3:
            b, k = bid - 2, ask
        elif a == 4:
            b, k = bid, ask + 2
        else:
            b, k = bid - 2, ask + 2
        out: list[Action] = []
        cap = me.position_limit // 2
        if me.position < cap and b > 0:
            out.append(PlaceOrder(Side.BUY, OrderType.LIMIT, qty, b, tag="rl"))
        if me.position > -cap:
            out.append(PlaceOrder(Side.SELL, OrderType.LIMIT, qty, k, tag="rl"))
        return out
