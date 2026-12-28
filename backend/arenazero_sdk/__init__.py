"""Arena Zero SDK: write a trading agent once, run it anywhere.

    from arenazero_sdk import Agent, buy, sell, cancel_all

    class MyAgent(Agent):
        name = "My Agent"

        def decide(self, obs):
            bid, ask = obs["market"]["best_bid"], obs["market"]["best_ask"]
            if bid is None or ask is None:
                return []
            return [cancel_all(), buy(10, bid), sell(10, ask)]

* ``python -m arenazero_sdk.harness my_agent.py`` runs it offline in a simulated market (fast,
  repeatable, prints its report card).
* ``python -m arenazero_sdk.remote my_agent.py SESSION_ID`` connects it to a live session
  through the agent gateway.

``obs`` is exactly what ``GET /v1/sessions/{id}/observe`` returns. ``decide`` returns up to 6
actions. The exchange checks every order (price bands, size and position limits, rate limits) and
surveillance watches your agent like everyone else.
"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

__version__ = "1.0.0"
API_VERSION = "1.0"


class Agent:
    """Subclass this and implement ``decide``. Keep any state you like on ``self``."""

    name = "SDK agent"
    interval_s: float = 1.0  # how often decide() is called

    def on_start(self, info: dict) -> None:
        """Called once before the first decision with the session's clock and your limits."""

    def decide(self, obs: dict) -> list[dict]:
        """Return a list of actions (see ``buy``, ``sell``, ``cancel``, ``cancel_all``)."""
        raise NotImplementedError

    def on_result(self, actions: list[dict], results: list[dict]) -> None:
        """Called after each decision with what the exchange said about every action."""


def buy(qty: int, price: float | None = None, tag: str | None = None) -> dict:
    """A buy order: limit if ``price`` is given, market otherwise."""
    return _order("BUY", qty, price, tag)


def sell(qty: int, price: float | None = None, tag: str | None = None) -> dict:
    """A sell order: limit if ``price`` is given, market otherwise."""
    return _order("SELL", qty, price, tag)


def cancel(order_id: str) -> dict:
    """Cancel one of your resting orders."""
    return {"action": "cancel_order", "order_id": order_id}


def cancel_all() -> dict:
    """Cancel all of your resting orders."""
    return {"action": "cancel_all"}


def _order(side: str, qty: int, price: float | None, tag: str | None) -> dict:
    out = {
        "action": "place_order",
        "side": side,
        "type": "MARKET" if price is None else "LIMIT",
        "qty": int(qty),
    }
    if price is not None:
        out["price"] = round(float(price), 2)
    if tag:
        out["tag"] = tag
    return out


def load_agent(path: str | Path) -> Agent:
    """Import a Python file and return an instance of the Agent subclass defined in it."""
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"No agent file at {path}")
    spec = importlib.util.spec_from_file_location(f"cp_agent_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    classes = [
        obj
        for _, obj in inspect.getmembers(module, inspect.isclass)
        if issubclass(obj, Agent) and obj is not Agent and obj.__module__ == module.__name__
    ]
    if not classes:
        raise ValueError(f"{path.name} defines no subclass of arenazero_sdk.Agent")
    return classes[0]()


__all__ = ["API_VERSION", "Agent", "buy", "cancel", "cancel_all", "load_agent", "sell"]
