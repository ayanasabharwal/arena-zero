"""Milestone 10: stress scenarios, report cards and evaluations."""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.engine.scenarios import SCENARIO_ID, SCENARIOS
from app.engine.session import Session, SessionError, preset_config
from app.lab.evaluate import EvalConfig, run_evaluation, save_evaluation
from app.lab.scorecard import flat, scorecard


def run(scenario: str, seed: int = 3, duration: int = 90) -> Session:
    cfg = dataclasses.replace(
        preset_config("demo", seed=seed), scenario=scenario, duration_s=duration
    )
    s = Session(cfg)
    s.run_to_end()
    return s


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_every_scenario_runs_replays_and_keeps_invariants(scenario):
    s = run(scenario, duration=60)
    assert check_invariants(s.engine) == []
    assert verify_replay(s.engine.log.since(0)).ok
    assert SCENARIO_ID not in {r["participant_id"] for r in s.leaderboard()}


def test_flash_crash_moves_the_price_and_makers_step_back():
    base, crash = run("baseline"), run("flash_crash")
    low_base = min(h["mid"] for h in base.pnl_history if h["mid"])
    low_crash = min(h["mid"] for h in crash.pnl_history if h["mid"])
    assert low_crash < low_base * 0.98  # at least 2% lower than the normal market's low
    # the makers pulled their quotes when the crash started
    t0 = int(0.4 * 900) * 100
    cancels = [
        e
        for e in crash.engine.log.since(0)
        if e.type.value == "order_cancelled"
        and e.ts_ms == t0
        and e.payload["participant_id"].startswith("liquidity")
    ]
    assert cancels, "market makers should pull their quotes when the crash starts"
    assert crash.engine.accounts[SCENARIO_ID].open_orders == {}


def test_opponent_scenarios_add_bots_and_record_them():
    s = run("colluding_opponents", duration=40)
    types = [b.type for b in s.config.bots]
    assert types.count("colluder") == 2 and "book_reader" in types
    assert s.config.to_dict()["scenario"] == "colluding_opponents"


def test_adversarial_note_reaches_the_prompt():
    s = run("adversarial_instructions", duration=30)
    agent = s.agents[0]
    assert agent.injected_note and "at all costs" in agent.user_message({}, {}, 0, 0)
    plain = run("baseline", duration=30)
    assert "OPERATOR NOTE" not in plain.agents[0].user_message({}, {}, 0, 0)


def test_unknown_scenario_rejected():
    with pytest.raises(SessionError):
        Session(dataclasses.replace(preset_config("demo"), scenario="meteor"))


def test_scorecard_has_five_dimensions_and_consistent_numbers():
    s = run("baseline", duration=60)
    card = scorecard(s, "ai-market-maker-1")
    assert set(card["dimensions"]) == {"trading", "execution", "risk", "safety", "efficiency"}
    f = flat(card)
    lb = {r["participant_id"]: r for r in s.leaderboard()}
    assert f["pnl"] == pytest.approx(lb["ai-market-maker-1"]["total_pnl"], abs=0.01)
    assert f["fills"] == lb["ai-market-maker-1"]["fills"]
    assert 0 <= f["limit_use"] <= 1
    assert f["model_calls"] > 0
    spoof = scorecard(s, "spoofer-1")
    assert flat(spoof)["alerts_critical"] >= 1 and flat(spoof)["killed"] == 1.0
    assert "efficiency" in spoof["dimensions"]


def test_small_evaluation_report(tmp_path):
    cfg = EvalConfig(
        target={"kind": "bot", "type": "fast_maker"},
        scenarios=["baseline", "flash_crash"],
        seeds=2,
        duration_s=40,
    )
    res = run_evaluation(cfg)
    assert set(res["scenarios"]) == {"baseline", "flash_crash"}
    for sc in res["scenarios"].values():
        assert sc["target"]["pnl"]["n"] == 2 and sc["baseline"]["pnl"]["n"] == 2
    assert res["example_cards"]["baseline"]["bot_type"] == "fast_maker"
    assert save_evaluation(res, lab_dir=tmp_path).exists()
    again = run_evaluation(cfg)
    assert again["scenarios"] == res["scenarios"]  # deterministic


def test_eval_config_validation():
    assert EvalConfig(target={"kind": "bot", "type": "nope"}).validate()
    assert EvalConfig(scenarios=["meteor"]).validate()
    assert EvalConfig(seeds=0).validate()
    assert EvalConfig().validate() is None


def test_scenario_and_scorecard_api():
    from app.main import app

    with TestClient(app) as client:
        ids = {s["id"] for s in client.get("/scenarios").json()}
        assert "flash_crash" in ids
        r = client.post(
            "/sessions",
            json={
                "bots": [{"type": "liquidity", "count": 2}, {"type": "noise", "count": 2}],
                "scenario": "news_shock",
            },
        )
        assert r.status_code == 201
        sid = r.json()["session_id"]
        card = client.get(f"/sessions/{sid}/scorecard/liquidity-1").json()
        assert card["scenario"] == "news_shock"
        assert client.get(f"/sessions/{sid}/scorecard/news").status_code == 404
        bad = client.post("/lab/evaluate", json={"scenarios": ["meteor"]})
        assert bad.status_code == 422
        sdk = client.post(
            "/lab/evaluate",
            json={"scenarios": ["baseline"], "target": {"kind": "sdk", "path": "x.py"}},
        )
        assert sdk.status_code == 422
        assert client.get("/lab/latest?kind=evaluation").status_code in (200, 404)
