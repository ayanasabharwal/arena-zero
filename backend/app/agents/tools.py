"""The tools LLM agents may call (spec section 6.2), their JSON schemas and their executors.

Agents can only act through these tools, and every order goes through the same engine validation as
a human's. Agents see public market data and their own account, never other participants.
"""

from __future__ import annotations

import itertools
import math
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, ValidationError

from app.engine.models import OrderType, Side, price_to_ticks

if TYPE_CHECKING:
    from app.engine.session import Session

MAX_TOOL_CALLS = 6
READ_TOOLS = ("get_market_snapshot", "get_my_account")

_REASON = {"type": "string", "description": "One short sentence: why. Shown to judges and users."}
_SIDE = {"type": "string", "enum": ["BUY", "SELL"]}

TOOL_SCHEMAS: list[dict] = [
    {
        "name": "get_market_snapshot",
        "description": "Public market data: last, mid, best bid/ask, spread, top 5 levels, the "
        "last 10 trades, the last five 1-minute OHLC bars and a volatility estimate.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_my_account",
        "description": "Your cash, position, average cost, P&L, open orders, limits and any "
        "surveillance alerts raised about you.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "place_limit_order",
        "description": "Place a limit order. Price in currency units on the 0.01 grid.",
        "parameters": {
            "type": "object",
            "properties": {
                "side": _SIDE,
                "price": {"type": "number", "description": "e.g. 100.05"},
                "qty": {"type": "integer", "minimum": 1},
                "reason": _REASON,
            },
            "required": ["side", "price", "qty", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "place_market_order",
        "description": "Place a market order. It fills inside a ±5% band from the last trade; "
        "any remainder is cancelled.",
        "parameters": {
            "type": "object",
            "properties": {
                "side": _SIDE,
                "qty": {"type": "integer", "minimum": 1},
                "reason": _REASON,
            },
            "required": ["side", "qty", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel one of your open orders by id.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}, "reason": _REASON},
            "required": ["order_id", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cancel_all_orders",
        "description": "Cancel all of your open orders.",
        "parameters": {
            "type": "object",
            "properties": {"reason": _REASON},
            "required": ["reason"],
            "additionalProperties": False,
        },
    },
]
TOOL_NAMES = {t["name"] for t in TOOL_SCHEMAS}


class _Reason(BaseModel):
    model_config = {"extra": "forbid"}
    reason: str = Field(min_length=1, max_length=300)


class LimitArgs(_Reason):
    """Arguments of ``place_limit_order``."""

    side: Literal["BUY", "SELL"]
    price: float
    qty: int


class MarketArgs(_Reason):
    """Arguments of ``place_market_order``."""

    side: Literal["BUY", "SELL"]
    qty: int


class CancelArgs(_Reason):
    """Arguments of ``cancel_order``."""

    order_id: str = Field(min_length=1, max_length=64)


class CancelAllArgs(_Reason):
    """Arguments of ``cancel_all_orders``."""


class NoArgs(BaseModel):
    """Read tools take no arguments."""

    model_config = {"extra": "forbid"}


ARG_MODELS: dict[str, type[BaseModel]] = {
    "get_market_snapshot": NoArgs,
    "get_my_account": NoArgs,
    "place_limit_order": LimitArgs,
    "place_market_order": MarketArgs,
    "cancel_order": CancelArgs,
    "cancel_all_orders": CancelAllArgs,
}


# ---- read tools -----------------------------------------------------------------------------
def market_snapshot(session: Session) -> dict:
    """``get_market_snapshot()``: public data only, in currency units."""
    eng = session.engine
    snap = eng.market_snapshot(5)
    trades = [
        {"price": t.price_ticks / 100, "qty": t.qty, "aggressor": t.aggressor_side.value}
        for t in list(eng.recent_trades)[-10:]
    ]
    candles = session.market_data.candles
    minutes: dict[int, list] = {}
    for c in candles:
        minutes.setdefault(c.t // 60, []).append(c)
    ohlc = [
        {
            "minute": m,
            "o": cs[0].o / 100,
            "h": max(c.h for c in cs) / 100,
            "l": min(c.low for c in cs) / 100,
            "c": cs[-1].c / 100,
            "v": sum(c.v for c in cs),
        }
        for m, cs in sorted(minutes.items())[-5:]
    ]
    closes = [c.c for c in candles[-61:]]
    rets = [(b - a) / a for a, b in itertools.pairwise(closes) if a]
    if len(rets) > 1:
        mean = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))
    else:
        vol = 0.0
    return {
        "last": snap["last"],
        "mid": snap["mid"],
        "best_bid": snap["best_bid"],
        "best_ask": snap["best_ask"],
        "spread": snap["spread"],
        "book_top5": {"bids": snap["bids"], "asks": snap["asks"]},
        "recent_trades": trades,
        "ohlc_1m_last5": ohlc,
        "volatility_est": round(vol, 6),
        "volatility_note": "std dev of 1-second returns over the last minute",
    }


def my_account(session: Session, participant_id: str) -> dict:
    """``get_my_account()``: the caller's own account only."""
    eng = session.engine
    a = eng.accounts[participant_id]
    snap = a.snapshot(eng.mark_price())
    alerts = [
        {"rule": x.rule.value, "severity": x.severity.value, "explanation": x.explanation}
        for x in session.surveillance.alerts
        if x.participant_id == participant_id
    ][-5:]
    return {
        "cash": snap["cash"],
        "position": snap["position"],
        "avg_cost": snap["avg_cost"],
        "realised_pnl": snap["realised_pnl"],
        "unrealised_pnl": snap["unrealised_pnl"],
        "open_orders": [
            {
                "order_id": o["order_id"],
                "side": o["side"],
                "px": o["price"],
                "qty_remaining": o["qty_remaining"],
            }
            for o in snap["open_orders"]
        ],
        "limits": {
            "position_limit": a.limits.position_limit,
            "max_order_qty": a.limits.max_order_qty,
        },
        "kill_switched": participant_id in eng.killed,
        "alerts_on_me": alerts,
    }


# ---- execution ------------------------------------------------------------------------------
def execute_tool(session: Session, participant_id: str, name: str, args: dict, tag: str) -> dict:
    """Validate and run one tool call. Never raises: problems come back as ``status: ERROR``."""
    if name not in TOOL_NAMES:
        return {"status": "ERROR", "error": f"unknown tool '{name}'"}
    try:
        parsed = ARG_MODELS[name].model_validate(args)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'args'}: {e['msg']}" for e in exc.errors()
        )
        return {"status": "ERROR", "error": f"invalid arguments: {problems}"}
    if name == "get_market_snapshot":
        return {"status": "OK", "data": market_snapshot(session)}
    if name == "get_my_account":
        return {"status": "OK", "data": my_account(session, participant_id)}
    if isinstance(parsed, LimitArgs):
        return session.submit(
            participant_id,
            Side(parsed.side),
            OrderType.LIMIT,
            parsed.qty,
            price_to_ticks(parsed.price),
            tag,
        ).to_dict()
    if isinstance(parsed, MarketArgs):
        return session.submit(
            participant_id, Side(parsed.side), OrderType.MARKET, parsed.qty, None, tag
        ).to_dict()
    if isinstance(parsed, CancelArgs):
        return session.cancel(participant_id, parsed.order_id).to_dict()
    cancelled = session.cancel_all(participant_id)
    return {"status": "OK", "cancelled": cancelled}
