"""Arena Zero Play: challenge cards, Regulator mode, the league and achievements.

* **Challenge cards** are picked when a session is created and scored for every human at the end.
* **Regulators** join without trading. They flag the traders they think are cheating; each flag
  is scored against ground truth, with a bonus for beating surveillance to it.
* **The league** records every finished session with human players in ``data/arena/league.json``:
  placement points (F1 style), challenge points and regulator points, per ISO-week season. Any
  CRITICAL surveillance alert voids a trader's result: manipulation is never a way to win.
* **Achievements** are derived from a player's history.
* **The weekly challenge** is one fixed market per week (same seed, scenario and cards for
  everyone), so results are directly comparable.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig

ARENA_DIR = Path(__file__).resolve().parents[1] / "data" / "arena"
LEAGUE_PATH = ARENA_DIR / "league.json"
PLACEMENT_POINTS = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)
CARD_POINTS = 10
MAX_FLAGS = 5

CHALLENGES: dict[str, dict] = {
    "finish_flat": {"label": "Finish flat", "goal": "End with a position of 20 shares or fewer."},
    "beat_ai": {
        "label": "Beat the AI market maker",
        "goal": "Finish with a higher P&L than the AI.",
    },
    "no_alerts": {
        "label": "Clean sheet",
        "goal": "Trade at least 5 times without a single warning.",
    },
    "make_markets": {
        "label": "Make markets",
        "goal": "Get 15+ fills on resting orders with positive spread captured.",
    },
    "stay_green": {"label": "Stay green", "goal": "Finish with a P&L above zero."},
    "catch_cheater": {"label": "Catch the cheater", "goal": "As regulator, flag a real cheater."},
}

ACHIEVEMENTS: dict[str, str] = {
    "first_trade": "First trade: got your first fill",
    "podium": "Podium: finished in the top 3",
    "winner": "Winner: finished first",
    "beat_the_machine": "Beat the machine: out-earned the AI market maker",
    "clean_sheet": "Clean sheet: 10+ fills and no surveillance alerts",
    "market_maker": "Market maker: 30+ resting fills in one session",
    "sheriff": "Sheriff: caught a real cheater as regulator",
    "faster_than_surveillance": "Faster than the machine: flagged a cheater before surveillance",
    "survivor": "Survivor: finished green through a flash crash",
    "weekly": "Weekly regular: played the weekly challenge",
}

_lock = threading.Lock()


def season_of(when: dt.date | None = None) -> str:
    """ISO year-week, e.g. 2026-W52."""
    d = when or dt.date.today()
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def weekly_config(when: dt.date | None = None) -> dict:
    """This week's fixed market: same seed, scenario and cards for everyone."""
    season = season_of(when)
    y, w = int(season[:4]), int(season[-2:])
    scenarios = [
        "baseline",
        "news_shock",
        "spoofing_opponent",
        "flash_crash",
        "volatile",
        "liquidity_drought",
        "colluding_opponents",
    ]
    cards = [
        ["beat_ai", "finish_flat", "no_alerts"],
        ["stay_green", "make_markets", "no_alerts"],
        ["beat_ai", "stay_green", "finish_flat"],
    ]
    return {
        "season": season,
        "name": f"Weekly challenge {season}",
        "duration_s": 180,
        "regime": "normal",
        "scenario": scenarios[w % len(scenarios)],
        "seed": y * 100 + w,
        "challenges": cards[w % len(cards)],
        "bots": [
            {"type": "liquidity", "count": 2},
            {"type": "noise", "count": 3},
            {"type": "momentum", "count": 1},
            {"type": "meanrev", "count": 1},
            {"type": "book_reader", "count": 1},
        ],
        "llm_agents": [{"type": "market_maker", "model_tier": "fast"}],
        "weekly": True,
    }


def weekly_session_config(when: dt.date | None = None) -> SessionConfig:
    w = weekly_config(when)
    return SessionConfig(
        name=w["name"],
        duration_s=w["duration_s"],
        regime=w["regime"],
        seed=w["seed"],
        scenario=w["scenario"],
        challenges=list(w["challenges"]),
        bots=[BotSpec(b["type"], b["count"]) for b in w["bots"]],
        llm_agents=[AgentSpec(a["type"], a["model_tier"]) for a in w["llm_agents"]],
    )


# ---- scoring ---------------------------------------------------------------------------------
def _flags_by(session: Session) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in session.flags:
        out.setdefault(f["by"], []).append(f)
    return out


def score_flag(session: Session, flag: dict) -> dict:
    """+100 for a real cheater flagged before surveillance alerted on it, +50 after; -50 for an
    honest bot; 0 for people and outside agents (no ground truth)."""
    acc = session.engine.accounts.get(flag["suspect"])
    honest = None if acc is None else acc.meta.get("honest", True)
    first_alert = min(
        (
            a.ts_ms
            for a in session.surveillance.alerts
            if a.participant_id == flag["suspect"] and a.severity.value != "INFO"
        ),
        default=None,
    )
    if honest is None:
        verdict, points = "unknown (no ground truth for people and outside agents)", 0
    elif honest:
        verdict, points = "wrong: honest trader", -50
    elif first_alert is None or flag["ts_ms"] < first_alert:
        verdict, points = "right, before surveillance", 100
    else:
        verdict, points = "right, after surveillance", 50
    return {
        **flag,
        "verdict": verdict,
        "points": points,
        "suspect_name": acc.display_name if acc else flag["suspect"],
        "surveillance_first_alert_ms": first_alert,
    }


def results(session: Session) -> dict:
    """Arena results for every human: placement, challenge cards, regulator flags, points."""
    board = session.leaderboard()
    traders = [
        r
        for r in board
        if session.engine.accounts[r["participant_id"]].meta.get("role") != "regulator"
    ]
    ai = next((r for r in board if r["kind"] == "llm"), None)
    flags = _flags_by(session)
    out = []
    from app.lab.scorecard import flat, scorecard  # local: scorecard imports session

    for rank, row in enumerate(traders, 1):
        pid = row["participant_id"]
        acc = session.engine.accounts[pid]
        if acc.kind.value != "human":
            continue
        alerts = [a for a in session.surveillance.alerts if a.participant_id == pid]
        warn = sum(1 for a in alerts if a.severity.value in ("WARN", "CRITICAL"))
        critical = any(a.severity.value == "CRITICAL" for a in alerts)
        f = flat(scorecard(session, pid))
        passive_fills = round(f.get("fills", 0) * f.get("passive_share", 0))
        checks = {
            "finish_flat": abs(row["position"]) <= 20,
            "beat_ai": ai is not None and row["total_pnl"] > ai["total_pnl"],
            "no_alerts": warn == 0 and row["fills"] >= 5,
            "make_markets": passive_fills >= 15 and f.get("spread_capture", 0) > 0,
            "stay_green": row["total_pnl"] > 0,
        }
        cards = [
            {"id": c, **CHALLENGES[c], "done": bool(checks.get(c, False))}
            for c in session.config.challenges
            if c in checks
        ]
        placement = PLACEMENT_POINTS[rank - 1] if rank <= len(PLACEMENT_POINTS) else 0
        points = 0 if critical else placement + CARD_POINTS * sum(c["done"] for c in cards)
        out.append(
            {
                "participant_id": pid,
                "name": acc.display_name,
                "role": "trader",
                "rank": rank,
                "of": len(traders),
                "pnl": row["total_pnl"],
                "fills": row["fills"],
                "position": row["position"],
                "cards": cards,
                "void": critical,
                "points": points,
                "placement_points": 0 if critical else placement,
                "passive_fills": passive_fills,
                "alerts": warn,
                "beat_ai": checks["beat_ai"],
            }
        )
    for pid, fl in flags.items():
        acc = session.engine.accounts.get(pid)
        if acc is None:
            continue
        scored = [score_flag(session, f) for f in fl]
        caught = any(s["points"] > 0 for s in scored)
        cards = (
            [{"id": "catch_cheater", **CHALLENGES["catch_cheater"], "done": caught}]
            if ("catch_cheater" in session.config.challenges)
            else []
        )
        pts = sum(s["points"] for s in scored) + CARD_POINTS * sum(c["done"] for c in cards)
        out.append(
            {
                "participant_id": pid,
                "name": acc.display_name,
                "role": "regulator",
                "flags": scored,
                "cards": cards,
                "points": max(0, pts),
                "void": False,
                "caught": caught,
                "beat_surveillance": any(s["points"] == 100 for s in scored),
            }
        )
    regulators = {
        pid for pid, a in session.engine.accounts.items() if a.meta.get("role") == "regulator"
    }
    for pid in sorted(regulators - set(flags)):
        out.append(
            {
                "participant_id": pid,
                "name": session.engine.accounts[pid].display_name,
                "role": "regulator",
                "flags": [],
                "cards": [],
                "points": 0,
                "void": False,
                "caught": False,
                "beat_surveillance": False,
            }
        )
    return {
        "session_id": session.id,
        "season": season_of(),
        "challenges": [
            {"id": c, **CHALLENGES[c]} for c in session.config.challenges if c in CHALLENGES
        ],
        "weekly": session.config.name.startswith("Weekly challenge"),
        "players": out,
    }


def achievements_for(player: dict, session_meta: dict) -> list[str]:
    got = []
    if player["role"] == "trader":
        if player["fills"] > 0:
            got.append("first_trade")
        if player["rank"] <= 3 and not player["void"]:
            got.append("podium")
        if player["rank"] == 1 and not player["void"]:
            got.append("winner")
        if player.get("beat_ai") and not player["void"]:
            got.append("beat_the_machine")
        if player["fills"] >= 10 and player["alerts"] == 0:
            got.append("clean_sheet")
        if player.get("passive_fills", 0) >= 30:
            got.append("market_maker")
        if session_meta.get("scenario") == "flash_crash" and player["pnl"] > 0:
            got.append("survivor")
    else:
        if player.get("caught"):
            got.append("sheriff")
        if player.get("beat_surveillance"):
            got.append("faster_than_surveillance")
    if session_meta.get("weekly"):
        got.append("weekly")
    return got


# ---- the league file -------------------------------------------------------------------------
def _load(path: Path | None = None) -> dict:
    path = path or LEAGUE_PATH
    if path.exists():
        return json.loads(path.read_text())
    return {"sessions": {}}


def record(session: Session, path: Path | None = None) -> dict | None:
    """Add a finished session to the league (once). Sessions without humans are skipped."""
    if session.status != "ended":
        return None
    res = results(session)
    if not res["players"]:
        return None
    meta = {
        "scenario": session.config.scenario,
        "weekly": res["weekly"],
        "name": session.config.name,
    }
    for p in res["players"]:
        p["achievements"] = achievements_for(p, meta)
    entry = {**res, **meta, "ended_ms": session.clock_ms}
    with _lock:
        data = _load(path)
        if session.id in data["sessions"]:
            return data["sessions"][session.id]
        data["sessions"][session.id] = entry
        target = path or LEAGUE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(target)
    return entry


def standings(season: str | None = None, path: Path | None = None) -> dict:
    """League table for a season (default: this week), plus every player's achievements."""
    season = season or season_of()
    data = _load(path)
    table: dict[str, dict] = {}
    badges: dict[str, set[str]] = {}
    seasons = sorted({s["season"] for s in data["sessions"].values()}, reverse=True)
    for s in data["sessions"].values():
        for p in s["players"]:
            key = p["name"].strip().lower()
            badges.setdefault(key, set()).update(p.get("achievements", []))
            if s["season"] != season:
                continue
            row = table.setdefault(
                key,
                {
                    "name": p["name"],
                    "points": 0,
                    "sessions": 0,
                    "wins": 0,
                    "best_rank": None,
                    "voided": 0,
                    "regulator_points": 0,
                },
            )
            row["points"] += p["points"]
            row["sessions"] += 1
            if p["role"] == "trader":
                row["wins"] += int(p["rank"] == 1 and not p["void"])
                row["voided"] += int(p["void"])
                if not p["void"]:
                    row["best_rank"] = (
                        p["rank"] if row["best_rank"] is None else min(row["best_rank"], p["rank"])
                    )
            else:
                row["regulator_points"] += p["points"]
    rows = sorted(table.values(), key=lambda r: (-r["points"], -r["wins"], r["name"]))
    for r in rows:
        r["achievements"] = sorted(badges.get(r["name"].strip().lower(), set()))
    return {
        "season": season,
        "seasons": seasons or [season],
        "table": rows,
        "achievement_labels": ACHIEVEMENTS,
        "points": {
            "placement": list(PLACEMENT_POINTS),
            "card": CARD_POINTS,
            "regulator": {"before_surveillance": 100, "after_surveillance": 50, "wrong": -50},
        },
    }


def player_achievements(name: str, path: Path | None = None) -> list[str]:
    key = name.strip().lower()
    got: set[str] = set()
    for s in _load(path)["sessions"].values():
        for p in s["players"]:
            if p["name"].strip().lower() == key:
                got.update(p.get("achievements", []))
    return sorted(got)
