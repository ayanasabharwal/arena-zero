"""Saved sessions.

When a session ends, everything its results and replay pages need is written to
``data/sessions/<id>/``: the full event log, the read models (report, leaderboard, alerts, Agent
Brain, report cards, Arena results), the full model-call records and the version record. After a
restart, finished sessions can still be opened, replayed and compared. The live session in memory
always wins; the archive is only read when the session is no longer in memory.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.engine.session import Session

SESSIONS_DIR = Path(__file__).resolve().parents[1] / "data" / "sessions"
INDEX_LIMIT = 200
_lock = threading.Lock()
_ID = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")


def _dir(session_id: str, root: Path | None) -> Path | None:
    if not _ID.match(session_id):
        return None
    return (root or SESSIONS_DIR) / session_id


def _write_json(path: Path, data: object, compress: bool = False) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    raw = json.dumps(data, separators=(",", ":")).encode()
    tmp.write_bytes(gzip.compress(raw) if compress else raw)
    tmp.replace(path)


def save(session: Session, root: Path | None = None) -> Path | None:
    """Write a finished session to disk. Returns the folder (None if the id is unusable)."""
    from app import arena
    from app.lab.scorecard import scorecard

    folder = _dir(session.id, root)
    if folder is None:
        return None
    visible = session.visible_accounts()
    cards = {}
    for a in visible:
        try:
            cards[a.participant_id] = scorecard(session, a.participant_id)
        except Exception:  # a report card must never stop a save
            continue
    try:
        arena_view = {"ended": True, **arena.results(session)}
    except Exception:
        arena_view = {"ended": True, "players": [], "placements": []}
    cards_meta = [
        {"id": c, **arena.CHALLENGES[c]} for c in session.config.challenges if c in arena.CHALLENGES
    ]
    board = session.leaderboard()
    humans = [r["display_name"] for r in board if r.get("kind") == "human"]
    summary = {
        "session_id": session.id,
        "name": session.config.name,
        "saved_at": int(time.time()),
        "duration_s": session.config.duration_s,
        "regime": session.config.regime,
        "scenario": session.config.scenario,
        "seed": session.config.seed,
        "end_reason": session.end_reason,
        "players": humans,
        "accounts": sorted(
            {a.meta["account"] for a in session.engine.accounts.values() if a.meta.get("account")}
        ),
        "winner": board[0]["display_name"] if board else None,
        "events": len(session.engine.log),
        "versions": session.versions,
    }
    read_models = {
        "summary": summary,
        "snapshot": {
            "session": session.clock(),
            "config": session.config.to_dict(),
            "market": session.engine.market_snapshot(10),
            "candles": session.market_data.last(300),
            "leaderboard": board,
        },
        "report": session.report(),
        "leaderboard": board,
        "alerts": [a.to_dict() for a in session.surveillance.alerts],
        "agents": session.agents_view(),
        "scorecards": cards,
        "arena": arena_view,
        "challenges": cards_meta,
        "flags": session.flags,
        "versions": session.versions,
    }
    with _lock:
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(folder / "session.json", read_models)
        _write_json(
            folder / "events.json.gz", [e.to_dict() for e in session.engine.log.since(0)], True
        )
        _write_json(
            folder / "model_calls.json.gz",
            {"prompts": session.prompts, "calls": session.model_calls},
            True,
        )
    return folder


def load(session_id: str, root: Path | None = None) -> dict | None:
    """The saved read models of a session, or None."""
    folder = _dir(session_id, root)
    if folder is None or not (folder / "session.json").exists():
        return None
    try:
        return json.loads((folder / "session.json").read_text())
    except ValueError:
        return None


def events(session_id: str, root: Path | None = None) -> list[dict] | None:
    """The saved event log."""
    folder = _dir(session_id, root)
    if folder is None or not (folder / "events.json.gz").exists():
        return None
    return json.loads(gzip.decompress((folder / "events.json.gz").read_bytes()))


def model_calls(session_id: str, root: Path | None = None) -> dict | None:
    """The saved model-call records (prompts by hash, and one record per call)."""
    folder = _dir(session_id, root)
    if folder is None or not (folder / "model_calls.json.gz").exists():
        return None
    return json.loads(gzip.decompress((folder / "model_calls.json.gz").read_bytes()))


def index(root: Path | None = None, account: str | None = None) -> list[dict]:
    """Summaries of saved sessions, newest first (optionally only one account's)."""
    base = root or SESSIONS_DIR
    if not base.exists():
        return []
    out = []
    for f in base.glob("*/session.json"):
        try:
            summary = json.loads(f.read_text())["summary"]
        except (ValueError, KeyError):
            continue
        if account and account.lower() not in [a.lower() for a in summary.get("accounts", [])]:
            continue
        out.append(summary)
    out.sort(key=lambda s: s.get("saved_at", 0), reverse=True)
    return out[:INDEX_LIMIT]
