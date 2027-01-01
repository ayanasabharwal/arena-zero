"""Arena Zero: connect your own trading agent to a live session. One file, no install.

Needs Python 3.9+ and nothing else (standard library only).

    1. Save this file and my_agent.py in the same folder.
    2. Open a session on the Arena Zero site and copy its id (top bar, "id ...").
    3. Press Start on the session, then run:

           python arenazero.py my_agent.py SESSION_ID

Your agent appears on the leaderboard under its ``name``. It trades through the same exchange
checks as everyone else (price bands, size and position limits, rate limits) and surveillance
watches it like any other trader. Your code runs on your computer; the server only receives your
orders.

Write an agent:

    from arenazero import Agent, buy, sell, cancel_all

    class MyAgent(Agent):
        name = "My Agent"
        interval_s = 1.0

        def decide(self, obs):
            bid, ask = obs["market"]["best_bid"], obs["market"]["best_ask"]
            if bid is None or ask is None:
                return []
            return [cancel_all(), buy(10, bid), sell(10, ask)]

``decide`` receives the observation (market snapshot, your account, the clock) and returns up to
6 actions. Use ``--url`` to point at another server (for example http://localhost:8000).
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

__version__ = "1.0.0"
API_VERSION = "1.0"
DEFAULT_URL = "https://arena-zero-production.up.railway.app"


class Agent:
    """Subclass this and implement ``decide``. Keep any state you like on ``self``."""

    name = "My Agent"
    interval_s: float = 1.0  # how often decide() is called, in seconds

    def on_start(self, info: dict) -> None:
        """Called once before the first decision with the first observation."""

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
    out = {"action": "place_order", "side": side, "type": "MARKET" if price is None else "LIMIT"}
    out["qty"] = int(qty)
    if price is not None:
        out["price"] = round(float(price), 2)
    if tag:
        out["tag"] = tag
    return out


class _Http:
    """Tiny JSON-over-HTTP client (standard library only)."""

    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")

    def call(self, method: str, path: str, body: dict | None = None, key: str | None = None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", f"arenazero-sdk/{__version__}")
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as err:
            try:
                detail = json.loads(err.read()).get("detail")
            except Exception:
                detail = None
            raise RuntimeError(f"{method} {path}: HTTP {err.code} {detail or ''}".strip()) from None
        except urllib.error.URLError as err:
            raise RuntimeError(f"Cannot reach {self.base}: {err.reason}") from None


def run(agent: Agent, session_id: str, url: str = DEFAULT_URL, quiet: bool = False) -> None:
    """Register, then observe, decide and act every ``agent.interval_s`` until the session ends."""
    http = _Http(url)
    meta = http.call("GET", "/v1/meta")
    if str(meta.get("api_version", "0")).split(".")[0] != API_VERSION.split(".")[0]:
        raise RuntimeError(f"Server API {meta.get('api_version')} vs this file's {API_VERSION}")
    reg = http.call("POST", f"/v1/sessions/{session_id}/agents", {"display_name": agent.name})
    key, pid = reg["api_key"], reg["participant_id"]
    if not quiet:
        print(f"Connected as {agent.name} ({pid}). Ctrl+C to stop.")
    started = False
    while True:
        obs = http.call("GET", f"/v1/sessions/{session_id}/observe", key=key)
        if not started:
            agent.on_start(obs)
            started = True
        status = obs["clock"]["status"]
        if status == "ended":
            if not quiet:
                print(f"Session ended. Final P&L {obs['me']['total_pnl']:.2f}")
            return
        if obs["me"].get("killed"):
            if not quiet:
                print("Kill-switched by surveillance. Stopping.")
            return
        if status == "running":
            actions = list(agent.decide(obs) or [])[:6]
            results = []
            if actions:
                results = http.call(
                    "POST", f"/v1/sessions/{session_id}/actions", {"actions": actions}, key=key
                )["results"]
            agent.on_result(actions, results)
            if not quiet:
                for a, r in zip(actions, results):
                    if r.get("status") in ("REJECTED", "ERROR"):
                        why = r.get("reason") or r.get("reject_reason") or ""
                        print(f"  {a.get('action')}: {r.get('status')} {why}")
                me = obs["me"]
                print(
                    f"t={obs['clock']['t_ms'] / 1000:6.1f}s  position={me['position']:>5}  "
                    f"P&L={me['total_pnl']:>9.2f}"
                )
        elif not quiet and not started:
            print("Waiting for the session to start...")
        time.sleep(max(0.2, float(agent.interval_s)))


def load_agent(path: str | Path) -> Agent:
    """Import a Python file and return an instance of the Agent subclass defined in it."""
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"No agent file at {path}")
    # Let the agent file do ``from arenazero import ...`` and get this very module.
    sys.modules.setdefault("arenazero", sys.modules[__name__])
    spec = importlib.util.spec_from_file_location(f"az_agent_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = sys.modules["arenazero"].Agent
    classes = [
        obj
        for _, obj in inspect.getmembers(module, inspect.isclass)
        if issubclass(obj, base) and obj is not base and obj.__module__ == module.__name__
    ]
    if not classes:
        raise ValueError(f"{path.name} defines no subclass of arenazero.Agent")
    return classes[0]()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Connect your agent to a live Arena Zero session")
    ap.add_argument("agent", help="Python file that defines a subclass of arenazero.Agent")
    ap.add_argument("session_id", help="the session id shown in the session's top bar")
    ap.add_argument("--url", default=DEFAULT_URL, help=f"API server (default {DEFAULT_URL})")
    args = ap.parse_args(argv)
    try:
        run(load_agent(args.agent), args.session_id, args.url)
    except KeyboardInterrupt:
        print("\nStopped.")
    except RuntimeError as err:
        print(f"Error: {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["API_VERSION", "Agent", "buy", "cancel", "cancel_all", "load_agent", "run", "sell"]
