"""Milestone 9: red-team bots, adaptive surveillance and the arms-race benchmark."""

from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient

from app.bots.redteam import BASELINE, TACTICS
from app.engine.matching import check_invariants
from app.engine.session import Session, preset_config
from app.lab.armsrace import (
    ArmsRaceConfig,
    RunRecord,
    model_flags,
    run_arms_race,
    run_market,
    save_results,
    score_detector,
)
from app.surveillance.adaptive import FEATURES, SuspicionModel, train_model
from app.surveillance.rules import Rule, Severity


def suspicion_alerts(session: Session) -> list:
    return [a for a in session.surveillance.alerts if a.rule is Rule.SUSPICION]


@pytest.fixture(scope="module")
def collusion_run() -> Session:
    s = Session(preset_config("collusion", seed=1))
    s.run_to_end()
    return s


@pytest.fixture(scope="module")
def redteam_run() -> Session:
    s = Session(preset_config("redteam", seed=1))
    s.run_to_end()
    return s


def test_new_presets_keep_invariants(collusion_run, redteam_run):
    for s in (collusion_run, redteam_run):
        assert check_invariants(s.engine) == []


def test_collusion_and_wash_are_flagged_by_the_adaptive_layer(collusion_run):
    flagged = {a.participant_id for a in suspicion_alerts(collusion_run)}
    assert {"colluder-1", "colluder-2", "wash-1", "wash-2"} <= flagged
    # the original rules alone see none of them as spoofers
    rule_hits = {
        a.participant_id
        for a in collusion_run.surveillance.alerts
        if a.rule in (Rule.SPOOFING, Rule.LAYERING)
    }
    assert not rule_hits & {"colluder-2", "wash-1", "wash-2"}


def test_adaptive_alerts_explain_themselves(collusion_run):
    alert = next(a for a in suspicion_alerts(collusion_run) if a.participant_id == "wash-1")
    ev = alert.evidence
    assert ev["suspicion"] >= ev["threshold"]
    assert ev["layers"] and ev["top_signals"]
    assert {s["layer"] for s in ev["top_signals"]} <= {"statistical", "temporal", "cross-agent"}
    assert "Suspicion" in alert.explanation


def test_adaptive_layer_never_kill_switches_by_default(collusion_run):
    # pattern-based suspicion goes to review; only the rules and hard limits kill
    assert not any(a.kill_switch for a in suspicion_alerts(collusion_run))
    assert "colluder-1" not in collusion_run.engine.killed


def test_honest_bots_not_flagged_in_red_team_market(redteam_run):
    honest = {pid for pid, a in redteam_run.engine.accounts.items() if a.meta.get("honest", True)}
    bad = [a for a in suspicion_alerts(redteam_run) if a.participant_id in honest]
    assert bad == []
    flagged = {a.participant_id for a in suspicion_alerts(redteam_run)}
    assert "adaptive_spoofer-1" in flagged


def test_tiny_markets_are_not_judged():
    s = Session(preset_config("calm", seed=2))
    s.run_to_end()
    assert suspicion_alerts(s) == []


def test_ground_truth_in_report(redteam_run):
    rows = {r["participant_id"]: r for r in redteam_run.report()["surveillance"]["participants"]}
    assert rows["layerer-1"]["honest"] is False and rows["layerer-1"]["attack"] == "layering"
    assert rows["book_reader-1"]["honest"] is True


def test_run_market_records_ground_truth_and_induced_fills():
    run = run_market(4242, "normal", "layering", {TACTICS[-1].key: 1.0}, 40)
    assert run.spoofer_pid in run.truth and not run.truth[run.spoofer_pid]["honest"]
    assert run.history and set(run.history[0]["x"]) == set(FEATURES)
    assert all("induced" in c for c in run.cycles)
    base = run_market(4242, "normal", "layering", {BASELINE: 1.0}, 40)
    assert all(c["fake_qty"] == 0 for c in base.cycles)


def test_model_round_trip_and_guards():
    rows = [({f: 0.0 for f in FEATURES}, 0)] * 30 + [
        ({**{f: 0.0 for f in FEATURES}, "episode_max": 1.0}, 1)
    ] * 30
    m = train_model(rows, "test", epochs=50)
    assert m.score({**{f: 0.0 for f in FEATURES}, "episode_max": 1.0}) > m.score(
        {f: 0.0 for f in FEATURES}
    )
    assert set(m.guards) == {"wash_pair", "collusion", "ignition"}
    assert m.score({**{f: 0.0 for f in FEATURES}, "wash_pair": 5.0}) >= 0.99
    m2 = SuspicionModel.from_dict(json.loads(json.dumps(m.to_dict())))
    x = {f: 0.3 for f in FEATURES}
    assert math.isclose(m.score(x), m2.score(x))


def test_score_detector_counts():
    run = RunRecord(
        seed=1,
        regime="normal",
        attack="layering",
        truth={
            "a": {
                "honest": False,
                "attack": "layering",
                "label": "A",
                "bot_type": "x",
                "first_ts": 0,
            },
            "b": {"honest": True, "attack": None, "label": "B", "bot_type": "y", "first_ts": 0},
            "c": {"honest": True, "attack": None, "label": "C", "bot_type": "y", "first_ts": 0},
        },
        history=[],
        rule_flags={"a": 3000, "b": 5000},
        pnl=[{"t": 1, "pnl": {"a": 2.0}}],
    )
    out = score_detector([run], lambda r: r.rule_flags)
    assert out["recall"] == 1 and out["fpr"] == 0.5 and out["precision"] == 0.5
    assert out["ttd_median_s"] == 3.0


def test_small_arms_race_is_deterministic_and_complete(tmp_path):
    cfg = ArmsRaceConfig(rounds=3, train_seeds=4, test_seeds=6, duration_s=30)
    a = run_arms_race(cfg)
    b = run_arms_race(cfg)
    for r in (a, b):
        r.pop("elapsed_s")
        r.pop("created_wall")
    assert a == b
    assert len(a["rounds"]) == 3
    for r in a["rounds"]:
        assert set(r["detectors"]) == {"rules", "static", "adaptive"}
        assert r["exam_tactic"]["tactic"]
    assert 0 <= a["baseline_fooled"] <= 1
    path = save_results(a, lab_dir=tmp_path)
    assert path.exists() and (tmp_path / "model_latest.json").exists()
    model = SuspicionModel.load(tmp_path / "model_latest.json")
    assert model.version.startswith("v3")
    small = run_arms_race(ArmsRaceConfig(rounds=1, train_seeds=1, test_seeds=2, duration_s=30))
    other = tmp_path / "small"
    save_results(small, lab_dir=other)
    assert not small["promoted"] and not (other / "model_latest.json").exists()
    assert isinstance(
        model_flags(run_market(77, "calm", "spoofing", {BASELINE: 1.0}, 40), model), dict
    )


def test_arms_race_config_validation():
    assert ArmsRaceConfig(rounds=0).validate()
    assert ArmsRaceConfig(test_seeds=1).validate()
    assert ArmsRaceConfig().validate() is None


def test_lab_api_endpoints():
    from app.main import app

    with TestClient(app) as client:
        bots = client.get("/bots").json()
        assert any(b["type"] == "colluder" and not b["honest"] for b in bots)
        assert any(b["type"] == "book_reader" and b["honest"] for b in bots)
        latest = client.get("/lab/latest")
        assert latest.status_code == 200 and latest.json()["kind"] == "arms_race"
        model = client.get("/lab/model").json()
        assert model["threshold"] > 0 and set(model["weights"]) == set(FEATURES)
        assert client.post("/lab/armsrace", json={"rounds": 0}).status_code == 422
        presets = {p["id"] for p in client.get("/presets").json()}
        assert {"redteam", "collusion"} <= presets
        created = client.post(
            "/sessions",
            json={"bots": [{"type": "liquidity", "count": 1}], "surveillance": "rules"},
        )
        assert created.status_code == 201
        assert client.get("/lab/jobs/nope").status_code == 404


def test_severity_enum_unchanged():
    assert {s.value for s in Severity} == {"INFO", "WARN", "CRITICAL"}
