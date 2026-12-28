"""Rebuild an engine from an event log, and check that the rebuild reproduces the log exactly."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.engine.events import OUTCOME_EVENTS, Event, EventType
from app.engine.matching import MatchingEngine
from app.engine.models import EngineConfig, OrderType, ParticipantKind, RiskLimits, Side


@dataclass
class ReplayCheck:
    """Result of :func:`verify_replay`."""

    ok: bool
    events_checked: int
    first_mismatch_seq: int | None = None
    detail: str = ""


def find_engine_config(events: Iterable[Event]) -> EngineConfig:
    """Read the engine config recorded in the first ``session_state`` event, or use defaults."""
    for event in events:
        if event.type is EventType.SESSION_STATE and "engine_config" in event.payload:
            return EngineConfig.from_dict(event.payload["engine_config"])
    return EngineConfig()


def replay(events: list[Event], config: EngineConfig | None = None) -> MatchingEngine:
    """Re-apply command events to a fresh engine. Outcome events are regenerated, not copied.

    Annotation events (alerts, agent decisions) are copied verbatim so sequence numbers line up.
    """
    engine = MatchingEngine(config or find_engine_config(events))
    for event in events:
        apply_event(engine, event)
    return engine


def apply_event(engine: MatchingEngine, event: Event) -> None:
    """Apply a single logged event to ``engine`` during replay."""
    p = event.payload
    t = event.type
    if t in OUTCOME_EVENTS:
        return
    if t is EventType.PARTICIPANT_JOINED:
        engine.add_participant(
            p["participant_id"],
            p["display_name"],
            ParticipantKind(p["kind"]),
            event.ts_ms,
            RiskLimits(**p["limits"]),
            p.get("meta"),
        )
    elif t is EventType.ORDER_SUBMITTED:
        engine.submit_order(
            p["participant_id"],
            Side(p["side"]),
            OrderType(p["type"]),
            p["qty"],
            p["price_ticks"],
            event.ts_ms,
            p.get("client_tag"),
            order_id=p["order_id"],
        )
    elif t is EventType.CANCEL_REQUESTED:
        if p["order_id"] == "*":
            engine.cancel_all(p["participant_id"], event.ts_ms, p.get("reason"))
        else:
            engine.cancel_order(p["participant_id"], p["order_id"], event.ts_ms, p.get("reason"))
    elif t is EventType.KILL_SWITCH:
        engine.kill_switch(p["participant_id"], event.ts_ms, p["reason"], p.get("alert_id"))
    elif t is EventType.KILL_RESET:
        engine.reset_kill(p["participant_id"], event.ts_ms)
    elif t is EventType.SESSION_STATE:
        info = {k: v for k, v in p.items() if k != "state"}
        engine.set_state(p["state"], event.ts_ms, info)
    else:
        engine.log.append(event.ts_ms, t, p)


def verify_replay(events: list[Event], config: EngineConfig | None = None) -> ReplayCheck:
    """Replay ``events`` and compare the regenerated log with the original, event by event."""
    engine = replay(events, config)
    rebuilt = engine.log.all()
    for original, again in zip(events, rebuilt, strict=False):
        if original != again:
            return ReplayCheck(
                False,
                len(events),
                original.seq,
                f"expected {original.type.value} {original.payload}, got "
                f"{again.type.value} {again.payload}",
            )
    if len(rebuilt) != len(events):
        return ReplayCheck(
            False, len(events), None, f"length differs: {len(events)} vs {len(rebuilt)}"
        )
    return ReplayCheck(True, len(events))
