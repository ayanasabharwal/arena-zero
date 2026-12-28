"""Milestone 14: challenge cards, Regulator mode, the league and achievements."""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest
from fastapi.testclient import TestClient

import app.arena as arena
from app.engine.session import Session, SessionError, preset_config


def demo(**kw) -> Session:
    cfg = dataclasses.replace(preset_config("demo", seed=4), duration_s=60, **kw)
    return Session(cfg)


def test_unknown_challenge_rejected():
    with pytest.raises(SessionError):
        demo(challenges=["fly_to_moon"])


def test_regulator_flags_are_scored_against_ground_truth():
    s = demo(challenges=["catch_cheater", "finish_flat"])
    reg = s.join_human("Reggie", role="regulator")
    trader = s.join_human("Tess")
    s.start()
    for _ in range(50):
        s.step()
    s.add_flag(reg.participant_id, "noise-1", "looks busy")  # honest: wrong
    for _ in range(120):
        s.step()
    s.add_flag(reg.participant_id, "spoofer-1", "fake size")  # real cheater
    with pytest.raises(SessionError):
        s.add_flag(reg.participant_id, "spoofer-1", "again")
    with pytest.raises(SessionError):
        s.add_flag(trader.participant_id, "spoofer-1", "traders can't flag")
    with pytest.raises(SessionError):
        s.add_flag(reg.participant_id, reg.participant_id, "self")
    s.run_to_end()
    res = arena.results(s)
    r = next(p for p in res["players"] if p["role"] == "regulator")
    verdicts = {f["suspect"]: f for f in r["flags"]}
    assert verdicts["noise-1"]["points"] == -50
    assert verdicts["spoofer-1"]["points"] in (50, 100)
    assert r["caught"] and r["cards"][0]["done"]
    t = next(p for p in res["players"] if p["role"] == "trader")
    assert t["name"] == "Tess" and [c["id"] for c in t["cards"]] == ["finish_flat"]
    assert t["cards"][0]["done"]  # never traded: flat
    assert t["points"] == arena.PLACEMENT_POINTS[t["rank"] - 1] + arena.CARD_POINTS


def test_critical_alert_voids_a_traders_result():
    s = demo()
    me = s.join_human("Spoofy")
    s.start()
    s.run_to_end()
    res = arena.results(s)
    p = next(x for x in res["players"] if x["participant_id"] == me.participant_id)
    assert not p["void"]
    # pretend surveillance had caught this human
    from app.surveillance.rules import Rule, Severity

    s.surveillance._raise(s.clock_ms, me.participant_id, Rule.SPOOFING, Severity.CRITICAL, "x", {})
    p = next(x for x in arena.results(s)["players"] if x["participant_id"] == me.participant_id)
    assert p["void"] and p["points"] == 0


def test_league_records_once_and_builds_standings(tmp_path):
    path = tmp_path / "league.json"
    s = demo(challenges=["stay_green"])
    s.join_human("Ayana")
    s.on_end.append(lambda sess: arena.record(sess, path))
    s.run_to_end()
    first = arena.record(s, path)
    again = arena.record(s, path)
    assert first == again
    table = arena.standings(path=path)
    row = next(r for r in table["table"] if r["name"] == "Ayana")
    assert row["sessions"] == 1 and "first_trade" not in row["achievements"]
    assert table["season"] == arena.season_of()


def test_sessions_without_humans_are_not_recorded(tmp_path):
    s = demo()
    s.run_to_end()
    assert arena.record(s, tmp_path / "l.json") is None


def test_weekly_config_is_fixed_for_the_week():
    monday, sunday = dt.date(2026, 12, 21), dt.date(2026, 12, 27)
    a, b = arena.weekly_config(monday), arena.weekly_config(sunday)
    assert a == b and a["season"] == "2026-W52"
    assert arena.weekly_config(dt.date(2026, 12, 28))["seed"] != a["seed"]
    cfg = arena.weekly_session_config(monday)
    Session(cfg)  # valid


def test_arena_api():
    from app.main import app

    with TestClient(app) as client:
        weekly = client.get("/arena/weekly").json()
        body = {
            k: weekly[k]
            for k in (
                "name",
                "duration_s",
                "regime",
                "scenario",
                "seed",
                "challenges",
                "bots",
                "llm_agents",
            )
        }
        created = client.post("/sessions", json=body)
        assert created.status_code == 201, created.text
        sid, admin = created.json()["session_id"], created.json()["admin_token"]
        rooms = client.get("/arena/rooms").json()
        assert any(r["session_id"] == sid for r in rooms)
        reg = client.post(f"/sessions/{sid}/join", json={"display_name": "R", "role": "regulator"})
        h = {"Authorization": f"Bearer {reg.json()['token']}"}
        assert (
            client.post(
                f"/sessions/{sid}/orders",
                headers=h,
                json={"side": "BUY", "type": "MARKET", "qty": 1},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/sessions/{sid}/flags", headers=h, json={"suspect_id": "noise-1"}
            ).status_code
            == 409
        )  # not running
        client.post(f"/sessions/{sid}/start", headers={"Authorization": f"Bearer {admin}"})
        ok = client.post(
            f"/sessions/{sid}/flags", headers=h, json={"suspect_id": "noise-1", "reason": "hmm"}
        )
        assert ok.status_code == 201
        assert len(client.get(f"/sessions/{sid}/flags", headers=h).json()) == 1
        live = client.get(f"/sessions/{sid}/arena").json()
        assert live["ended"] is False and len(live["challenges"]) == 3
        rooms = {r["session_id"]: r for r in client.get("/arena/rooms").json()}
        assert rooms[sid]["regulators"] == 1
        client.post(f"/sessions/{sid}/end", headers={"Authorization": f"Bearer {admin}"})
        done = client.get(f"/sessions/{sid}/arena").json()
        assert done["ended"] and done["weekly"]
        league = client.get("/arena/league").json()
        assert any(r["name"] == "R" for r in league["table"])
        assert "weekly" in client.get("/arena/players/R").json()["achievements"]
        assert "catch_cheater" in client.get("/arena/challenges").json()["challenges"]
