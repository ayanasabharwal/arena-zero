"""WebSocket fan-out for one session.

Server -> client messages (JSON, each with a ``type``):

* ``session``      clock and state (on connect, on every state change, and every second)
* ``book``         top 10 levels per side (at most once per tick, so <= 10 per second)
* ``trade``        ``{"trades": [...]}``: every new trade since the last push (anonymous tape)
* ``candle``       ``{"candles": [...]}``: new or updated 1-second candles
* ``account``      the connected participant's own account (only with a participant token)
* ``leaderboard``  every 2 seconds
* ``alert``        ``{"alerts": [...]}``: every new surveillance alert
* ``agent_decision`` ``{"agents": [...], "decisions": [...]}``: each LLM agent decision (tool calls,
                   arguments, results, rationale, tokens, cost) plus every agent's stats and budget

Client -> server: ``{"type": "ping"}`` (answered with ``{"type": "pong"}``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from fastapi import WebSocket

from app.api.mask import public
from app.engine.events import EventType
from app.engine.session import Session

BOOK_LEVELS = 10
LEADERBOARD_EVERY_MS = 2000
CLOCK_EVERY_MS = 1000
INITIAL_CANDLES = 600
INITIAL_TRADES = 60


def trade_view(payload: dict) -> dict:
    """Public, anonymous view of a trade."""
    return {
        "id": payload["trade_id"],
        "ts_ms": payload["ts_ms"],
        "price": payload["price_ticks"] / 100,
        "qty": payload["qty"],
        "aggressor": payload["aggressor_side"],
    }


def book_view(session: Session) -> dict:
    """Top-of-book message."""
    snap = session.engine.market_snapshot(BOOK_LEVELS)
    return {"type": "book", **snap}


@dataclass
class Client:
    """One connected browser."""

    ws: WebSocket
    participant_id: str | None


@dataclass
class WsHub:
    """Tracks clients for a session and pushes what changed since the last flush."""

    session: Session
    clients: list[Client] = field(default_factory=list)
    cursor: int = 0
    last_leaderboard_ms: int = -LEADERBOARD_EVERY_MS
    last_clock_ms: int = -CLOCK_EVERY_MS

    async def connect(self, ws: WebSocket, participant_id: str | None) -> Client:
        """Register a client and send it the full current state."""
        client = Client(ws, participant_id)
        s = self.session

        async def send(msg: dict) -> None:
            await ws.send_json(public(s, msg))

        await send({"type": "session", **s.clock()})
        await send(book_view(s))
        trades = [trade_view(t.to_dict()) for t in list(s.engine.recent_trades)[-INITIAL_TRADES:]]
        await send({"type": "trade", "trades": trades, "initial": True})
        await send(
            {"type": "candle", "candles": s.market_data.last(INITIAL_CANDLES), "initial": True}
        )
        await send({"type": "leaderboard", "rows": s.leaderboard()})
        await send(
            {
                "type": "alert",
                "alerts": [a.to_dict() for a in s.surveillance.alerts],
                "initial": True,
            }
        )
        decisions = [d for a in s.agents for d in a.history]
        decisions.sort(key=lambda d: d["decision"])
        await send(self._agents_message(decisions, initial=True))
        if participant_id:
            await send(self._account_message(participant_id))
        self.clients.append(client)
        return client

    def disconnect(self, client: Client) -> None:
        """Forget a client."""
        if client in self.clients:
            self.clients.remove(client)

    def _agents_message(self, decisions: list[dict], initial: bool = False) -> dict:
        agents = [a.describe() for a in self.session.agents]
        return {
            "type": "agent_decision",
            "agents": agents,
            "decisions": decisions,
            "initial": initial,
        }

    def _account_message(self, participant_id: str) -> dict:
        s = self.session
        account = s.engine.accounts[participant_id]
        return {
            "type": "account",
            **account.snapshot(s.engine.mark_price()),
            "killed": participant_id in s.engine.killed,
        }

    def pending(self) -> list[dict]:
        """Build the broadcast messages for everything that happened since the last flush."""
        s = self.session
        events = s.engine.log.since(self.cursor)
        self.cursor = s.engine.log.last_seq
        messages: list[dict] = []
        trades: list[dict] = []
        alerts: list[dict] = []
        decisions: list[dict] = []
        book_changed = False
        state_changed = False
        for event in events:
            t = event.type
            if t is EventType.TRADE:
                trades.append(trade_view(event.payload))
                book_changed = True
            elif t in (EventType.ORDER_ACCEPTED, EventType.ORDER_CANCELLED):
                book_changed = True
            elif t is EventType.ALERT_RAISED:
                alerts.append(event.payload)
            elif t is EventType.AGENT_DECISION:
                decisions.append(event.payload)
            elif t is EventType.SESSION_STATE:
                state_changed = True
        if state_changed or s.clock_ms - self.last_clock_ms >= CLOCK_EVERY_MS:
            self.last_clock_ms = s.clock_ms
            messages.append({"type": "session", **s.clock()})
        if book_changed:
            messages.append(book_view(s))
        if trades:
            messages.append({"type": "trade", "trades": trades})
        candles = s.market_data.take_dirty()
        if candles:
            messages.append({"type": "candle", "candles": candles})
        if alerts:
            messages.append({"type": "alert", "alerts": alerts})
        if decisions:
            messages.append(self._agents_message(decisions))
        if state_changed or s.clock_ms - self.last_leaderboard_ms >= LEADERBOARD_EVERY_MS:
            self.last_leaderboard_ms = s.clock_ms
            messages.append({"type": "leaderboard", "rows": s.leaderboard()})
        return messages

    async def flush(self) -> None:
        """Send pending updates to every client (and each participant its own account).

        All messages are built synchronously first, so a slow client never sees a half-updated
        session; only the sends await.
        """
        messages = [json.dumps(public(self.session, m)) for m in self.pending()]
        if not self.clients:
            return
        outbox = [
            (
                client,
                messages
                + (
                    [json.dumps(public(self.session, self._account_message(client.participant_id)))]
                    if client.participant_id
                    else []
                ),
            )
            for client in list(self.clients)
        ]
        for client, texts in outbox:
            try:
                for text in texts:
                    await client.ws.send_text(text)
            except Exception:
                self.disconnect(client)
