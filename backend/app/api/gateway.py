"""The agent gateway: a small, versioned API for outside trading agents.

The gateway is the safety boundary. An agent holds an API key for one participant in one session.
It can read the public market and its own account, and it can place or cancel its own orders.
Every order still goes through the exchange's own checks (bands, limits, rate limits, the kill
switch) and is watched by surveillance like anyone else's. Agents never touch exchange internals.

The same ``observe`` and ``apply_actions`` functions back the HTTP API and the SDK's local
harness, so an agent behaves identically in both.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from app.engine.models import OrderType, Side, price_to_ticks
from app.engine.session import Session

API_VERSION = "1.0"
MAX_ACTIONS = 6
MAX_AGENTS_PER_SESSION = 4
REQUESTS_PER_S = 20  # HTTP requests per API key per second (orders are also rate limited)
RECENT = 20

ACTION_SCHEMAS = {
    "place_order": {
        "side": "BUY | SELL",
        "type": "LIMIT | MARKET",
        "qty": "integer shares, 1-500",
        "price": "currency, required for LIMIT, multiple of 0.01",
        "tag": "optional string you choose (shows in your fills)",
    },
    "cancel_order": {"order_id": "an id from observe().me.open_orders"},
    "cancel_all": {},
}


def meta() -> dict:
    """What the gateway offers, for discovery and SDK version checks."""
    return {
        "api_version": API_VERSION,
        "endpoints": {
            "register": "POST /v1/sessions/{session_id}/agents {name} -> {participant_id, api_key}",
            "observe": "GET /v1/sessions/{session_id}/observe",
            "act": "POST /v1/sessions/{session_id}/actions {actions: [...]}",
        },
        "actions": ACTION_SCHEMAS,
        "limits": {
            "max_actions_per_request": MAX_ACTIONS,
            "requests_per_second": REQUESTS_PER_S,
            "orders_per_second": 10,
            "position_limit": 1000,
            "max_order_qty": 500,
            "agents_per_session": MAX_AGENTS_PER_SESSION,
        },
        "auth": "Authorization: Bearer <api_key>",
        "units": "prices in currency (tick 0.01), quantities in shares, money in currency",
    }


def observe(session: Session, pid: str) -> dict:
    """Everything an agent may see: clock, public market, recent public trades, its own account
    and its own recent fills. Nothing about other traders' accounts or orders."""
    eng = session.engine
    acc = eng.accounts[pid]
    mark = eng.mark_price()
    trades = list(eng.recent_trades)[-RECENT:]
    mine = [t for t in eng.recent_trades if pid in (t.buyer_id, t.seller_id)][-RECENT:]
    return {
        "api_version": API_VERSION,
        "clock": {
            "status": session.status,
            "t_ms": session.clock_ms,
            "remaining_ms": max(0, session.duration_ms - session.clock_ms),
            "regime": session.config.regime,
        },
        "market": eng.market_snapshot(10),
        "recent_trades": [
            {
                "t_ms": t.ts_ms,
                "price": t.price_ticks / 100,
                "qty": t.qty,
                "aggressor": t.aggressor_side.value,
            }
            for t in trades
        ],
        "me": {
            "participant_id": pid,
            "position": acc.position,
            "cash": float(acc.cash) / 100,
            "avg_cost": round(float(acc.avg_cost) / 100, 4),
            "realised_pnl": round(float(acc.realised) / 100, 2),
            "unrealised_pnl": round(float(acc.unrealised(mark)) / 100, 2),
            "total_pnl": round(float(acc.total_pnl(mark)) / 100, 2),
            "open_orders": [
                {
                    "order_id": o.order_id,
                    "side": o.side.value,
                    "price": o.price_ticks / 100 if o.price_ticks is not None else None,
                    "qty_remaining": o.remaining_qty,
                    "tag": o.client_tag,
                }
                for o in sorted(acc.open_orders.values(), key=lambda o: o.seq)
            ],
            "limits": acc.limits.to_dict(),
            "killed": pid in eng.killed,
        },
        "my_fills": [
            {
                "t_ms": t.ts_ms,
                "side": "BUY" if t.buyer_id == pid else "SELL",
                "price": t.price_ticks / 100,
                "qty": t.qty,
            }
            for t in mine
        ],
    }


def validate_action(a: object) -> tuple[dict | None, str | None]:
    """Check one action against the schema. Returns (clean action, error)."""
    if not isinstance(a, dict):
        return None, "each action must be an object"
    kind = a.get("action")
    if kind == "place_order":
        side, typ, qty = a.get("side"), a.get("type", "LIMIT"), a.get("qty")
        if side not in ("BUY", "SELL"):
            return None, "side must be BUY or SELL"
        if typ not in ("LIMIT", "MARKET"):
            return None, "type must be LIMIT or MARKET"
        if not isinstance(qty, int) or isinstance(qty, bool):
            return None, "qty must be an integer"
        price = a.get("price")
        if typ == "LIMIT" and (not isinstance(price, int | float) or isinstance(price, bool)):
            return None, "LIMIT orders need a numeric price"
        tag = a.get("tag")
        if tag is not None and (not isinstance(tag, str) or len(tag) > 32):
            return None, "tag must be a string of at most 32 characters"
        return {
            "action": kind,
            "side": side,
            "type": typ,
            "qty": qty,
            "price": price,
            "tag": tag,
        }, None
    if kind == "cancel_order":
        if not isinstance(a.get("order_id"), str):
            return None, "cancel_order needs an order_id"
        return {"action": kind, "order_id": a["order_id"]}, None
    if kind == "cancel_all":
        return {"action": kind}, None
    return None, "action must be place_order, cancel_order or cancel_all"


def apply_actions(session: Session, pid: str, actions: list) -> list[dict]:
    """Run up to MAX_ACTIONS actions through the exchange. One result per action, in order;
    actions past the cap are not run and say so."""
    results: list[dict] = []
    for i, raw in enumerate(actions):
        if i >= MAX_ACTIONS:
            results.append({"status": "IGNORED", "reason": f"more than {MAX_ACTIONS} actions"})
            continue
        a, err = validate_action(raw)
        if err or a is None:
            results.append({"status": "ERROR", "reason": err})
            continue
        if a["action"] == "place_order":
            ticks = price_to_ticks(a["price"]) if a["type"] == "LIMIT" else None
            if a["type"] == "LIMIT" and ticks is None:
                results.append({"status": "ERROR", "reason": "price must be a multiple of 0.01"})
                continue
            res = session.submit(
                pid, Side(a["side"]), OrderType(a["type"]), a["qty"], ticks, tag=a["tag"]
            )
            results.append(res.to_dict())
        elif a["action"] == "cancel_order":
            results.append(session.cancel(pid, a["order_id"]).to_dict())
        else:
            results.append({"status": "OK", "cancelled": session.cancel_all(pid)})
    return results


class KeyRateLimiter:
    """Per-API-key request limiter for the HTTP gateway (orders have their own engine limit)."""

    def __init__(self, per_s: int = REQUESTS_PER_S) -> None:
        self.per_s = per_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 1.0:
            q.popleft()
        if len(q) >= self.per_s:
            return False
        q.append(now)
        return True
