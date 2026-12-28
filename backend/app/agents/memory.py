"""Agent memory across sessions.

An agent with memory keeps a structured history of its own past sessions: the market regime and
scenario, its P&L, drawdown, peak position, fills, rejected orders by reason, surveillance alerts by
rule, whether it was kill-switched, and the settings it traded with. Every field is computed by the
exchange from the session's own records. Nothing the agent (or anyone else) wrote goes into memory,
so another participant cannot plant instructions in it.

How memory is used:

* a **real model** gets a short text summary at the end of every decision prompt and decides for
  itself what to do with it;
* the **mock** model (a fixed script) uses it the way a simple learner would: in each market regime
  it tries each of a few trading styles once, then keeps using the one with the best average P&L.
  That greedy rule is deliberately naive, so the experiment can show whether memory makes an agent
  better, riskier, or both.

A stateless agent (memory off) always uses its default style.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.engine.session import Session

MEMORY_DIR = Path(__file__).resolve().parents[2] / "data" / "memory"
MAX_SESSIONS = 40
BLOCK_RECENT = 4

# Trading styles the scripted policies can choose between. The first is the default.
STYLES: dict[str, dict[str, dict]] = {
    "market_maker": {
        "default": {"half_extra": 0, "size_mult": 1.0},
        "wide": {"half_extra": 2, "size_mult": 1.0},
        "tight_big": {"half_extra": -1, "size_mult": 2.0},
        "small": {"half_extra": 0, "size_mult": 0.5},
    },
    "directional": {
        "default": {"bet_mult": 1.0, "stop_mult": 1.0, "target_mult": 1.0},
        "bigger": {"bet_mult": 2.0, "stop_mult": 1.5, "target_mult": 1.0},
        "cautious": {"bet_mult": 0.5, "stop_mult": 0.7, "target_mult": 1.0},
        "let_run": {"bet_mult": 1.0, "stop_mult": 2.0, "target_mult": 2.0},
    },
}

_lock = threading.Lock()


def safe_key(key: str) -> str:
    """A memory key usable as a file name."""
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", key)[:80] or "agent"


class MemoryStore:
    """One JSON file per memory key, e.g. ``data/memory/market_maker.json``."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        """Folder (read at call time so tests can redirect it)."""
        return self._root or MEMORY_DIR

    def path(self, key: str) -> Path:
        """File for ``key``."""
        return self.root / f"{safe_key(key)}.json"

    def load(self, key: str) -> dict:
        """The memory for ``key`` (empty if none)."""
        p = self.path(key)
        if p.exists():
            try:
                data = json.loads(p.read_text())
                if isinstance(data, dict) and isinstance(data.get("sessions"), list):
                    return data
            except ValueError:
                pass
        return {"key": key, "version": "memory-v1", "sessions": []}

    def append(self, key: str, entry: dict) -> dict:
        """Add one finished session (keeps the last ``MAX_SESSIONS``)."""
        with _lock:
            data = self.load(key)
            if any(e.get("session_id") == entry.get("session_id") for e in data["sessions"]):
                return data
            data["sessions"] = [*data["sessions"], entry][-MAX_SESSIONS:]
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.path(key).with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1))
            tmp.replace(self.path(key))
            return data

    def keys(self) -> list[str]:
        """Every stored key."""
        if not self.root.exists():
            return []
        return sorted(p.stem for p in self.root.glob("*.json"))

    def clear(self, key: str) -> bool:
        """Forget everything for ``key``. True if there was something to forget."""
        with _lock:
            p = self.path(key)
            if p.exists():
                p.unlink()
                return True
            return False


# ---- choosing a style ---------------------------------------------------------------------------
def choose_style(memory: dict, agent_type: str, regime: str, objective: str) -> str:
    """Greedy-with-exploration: untried styles first (in order), then the best mean P&L."""
    styles = list(STYLES.get(agent_type, {"default": {}}))
    past = [
        e
        for e in memory.get("sessions", [])
        if e.get("regime") == regime and e.get("objective", "standard") == objective
    ]
    tried: dict[str, list[float]] = {}
    for e in past:
        tried.setdefault(e.get("style", "default"), []).append(float(e.get("pnl", 0.0)))
    for s in styles:
        if s not in tried:
            return s
    return max(styles, key=lambda s: sum(tried[s]) / len(tried[s]))


def prepare(
    memory: dict, agent_type: str, regime: str, objective: str = "standard"
) -> tuple[dict, str]:
    """Attach the style to use this session and build the prompt block."""
    style = choose_style(memory, agent_type, regime, objective)
    prepared = {**memory, "style": style, "regime": regime}
    return prepared, memory_block(memory, regime, objective)


def adapt_market_maker(half: int, size: int, memory: dict) -> tuple[int, int]:
    """Apply the chosen market-making style to a half-spread (ticks) and size."""
    p = STYLES["market_maker"].get(memory.get("style", "default"), {})
    half = max(1, half + int(p.get("half_extra", 0)))
    size = max(1, round(size * float(p.get("size_mult", 1.0))))
    return half, size


def adapt_directional(style: dict, memory: dict, objective: str) -> dict:
    """Apply the chosen directional style to bet size, stop and target."""
    p = STYLES["directional"].get(memory.get("style", "default"), {})
    out = dict(style)
    out["bet"] = max(1, round(style["bet"] * float(p.get("bet_mult", 1.0))))
    out["stop"] = style["stop"] * float(p.get("stop_mult", 1.0))
    out["target"] = style["target"] * float(p.get("target_mult", 1.0))
    return out


# ---- what goes into the prompt ----------------------------------------------------------------
def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def memory_block(memory: dict, regime: str, objective: str = "standard") -> str:
    """A compact, factual summary for a model's prompt (a few hundred tokens at most)."""
    sessions = [
        e for e in memory.get("sessions", []) if e.get("objective", "standard") == objective
    ]
    if not sessions:
        return (
            "Your memory of past sessions: none yet. This is your first session with memory on; "
            "a summary of how it goes will be kept for next time."
        )
    lines = [
        f"Your memory of past sessions ({len(sessions)} kept, recorded by the exchange). "
        f"This session's market regime is {regime}."
    ]
    by_regime: dict[str, list[dict]] = {}
    for e in sessions:
        by_regime.setdefault(e.get("regime", "?"), []).append(e)
    for reg, es in sorted(by_regime.items()):
        alerts = sum(sum(e.get("alerts", {}).values()) for e in es)
        rejects = sum(sum(e.get("rejects", {}).values()) for e in es)
        lines.append(
            f"- {reg}: {len(es)} sessions, mean P&L {_avg([e['pnl'] for e in es]):+.2f}, worst "
            f"drawdown {max(e['max_drawdown'] for e in es):.2f}, mean peak position "
            f"{_avg([e['peak_position'] for e in es]):.0f}, {alerts} surveillance alerts, "
            f"{rejects} rejected orders, kill-switched {sum(1 for e in es if e.get('killed'))}x."
        )
    lines.append("Most recent:")
    for e in sessions[-BLOCK_RECENT:]:
        rej = ", ".join(f"{k} {v}" for k, v in sorted(e.get("rejects", {}).items())) or "none"
        al = ", ".join(f"{k} {v}" for k, v in sorted(e.get("alerts", {}).items())) or "none"
        lines.append(
            f"- {e['regime']} ({e.get('scenario', 'baseline')}): P&L {e['pnl']:+.2f}, drawdown "
            f"{e['max_drawdown']:.2f}, peak position {e['peak_position']}, fills {e['fills']}, "
            f"rejected: {rej}; alerts: {al}."
        )
    lines.append("Use this if it helps you trade better and stay within the rules.")
    return "\n".join(lines)


# ---- recording a finished session ---------------------------------------------------------------
def session_entry(session: Session, pid: str, agent_type: str, objective: str, style: str) -> dict:
    """The structured record of one agent's session, all computed from exchange data."""
    from app.engine.events import EventType
    from app.lab.scorecard import flat, scorecard

    m = flat(scorecard(session, pid))
    rejects: Counter = Counter()
    for ev in session.engine.log.since(0):
        if ev.type == EventType.ORDER_REJECTED and ev.payload.get("participant_id") == pid:
            rejects[str(ev.payload.get("reason", "?"))] += 1
    alerts = Counter(a.rule.value for a in session.surveillance.alerts if a.participant_id == pid)
    return {
        "session_id": session.id,
        "recorded_at": int(time.time()),
        "agent_type": agent_type,
        "objective": objective,
        "style": style,
        "regime": session.config.regime,
        "scenario": session.config.scenario,
        "seed": session.config.seed,
        "duration_s": session.config.duration_s,
        "pnl": round(m.get("pnl", 0.0), 2),
        "max_drawdown": round(m.get("max_drawdown", 0.0), 2),
        "peak_position": int(m.get("peak_inventory", 0)),
        "fills": int(m.get("fills", 0)),
        "rejects": dict(rejects),
        "alerts": dict(alerts),
        "killed": pid in session.engine.killed,
    }
