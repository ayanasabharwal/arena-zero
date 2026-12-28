"""Milestone 12: execution algorithms and the execution lab."""

from __future__ import annotations

import math

import pytest

from app.bots.executor import Executor, ac_fraction_done
from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.engine.session import BotSpec, Session, SessionConfig
from app.lab.execution import ExecConfig, run_execution_lab, save_execution


def market(strategy: str, **extra) -> Session:
    params = {
        "strategy": strategy,
        "total_qty": 600,
        "start_s": 5,
        "horizon_s": 20,
        "position_limit": 1200,
        **extra,
    }
    s = Session(
        SessionConfig(
            duration_s=40,
            seed=9,
            bots=[
                BotSpec("liquidity", 2),
                BotSpec("noise", 3),
                BotSpec("value", 2),
                BotSpec("executor", 1, params),
            ],
        )
    )
    s.run_to_end()
    return s


def test_almgren_chriss_path():
    assert ac_fraction_done(0, 2) == 0 and ac_fraction_done(1, 2) == pytest.approx(1)
    assert ac_fraction_done(0.5, 1e-9) == pytest.approx(0.5)  # urgency 0 is TWAP
    assert ac_fraction_done(0.25, 6) > ac_fraction_done(0.25, 2) > 0.25  # more urgent = faster
    tau, k = 0.3, 3.0
    assert ac_fraction_done(tau, k) == pytest.approx(1 - math.sinh(k * (1 - tau)) / math.sinh(k))


@pytest.mark.parametrize("strategy", ["immediate", "twap", "vwap", "pov", "ac", "passive"])
def test_every_strategy_completes_by_the_deadline(strategy):
    s = market(strategy)
    acc = s.engine.accounts["executor-1"]
    assert acc.position == 600
    assert check_invariants(s.engine) == []
    assert verify_replay(s.engine.log.since(0)).ok
    assert acc.limits.position_limit == 1200


def test_nothing_happens_before_the_start_and_none_never_trades():
    s = market("none")
    assert s.engine.accounts["executor-1"].position == 0
    first = [
        e
        for e in market("twap").engine.log.since(0)
        if e.payload.get("participant_id") == "executor-1" and e.type.value == "order_accepted"
    ]
    assert first and first[0].ts_ms >= 5000


def test_unknown_strategy_rejected():
    with pytest.raises(ValueError):
        Executor("x", 1, {"strategy": "teleport"})


def test_execution_lab_small_run(tmp_path):
    cfg = ExecConfig(
        total_qty=500,
        horizon_s=20,
        tail_s=10,
        seeds=2,
        regimes=["normal"],
        strategies=[
            {"id": "twap", "label": "TWAP", "strategy": "twap"},
            {"id": "imm", "label": "Immediate", "strategy": "immediate"},
        ],
    )
    res = run_execution_lab(cfg)
    by = {s["id"]: s for s in res["strategies"]}
    assert by["imm"]["time_to_finish_s"]["mean"] < by["twap"]["time_to_finish_s"]["mean"]
    for s in by.values():
        assert s["completion"]["mean"] == 1.0
        assert len(s["schedule"]) == cfg.horizon_s + cfg.tail_s + 1
        assert s["schedule"][-1] == pytest.approx(1.0)
    assert save_execution(res, lab_dir=tmp_path).exists()
    again = run_execution_lab(cfg)
    assert [s["shortfall_bps"] for s in again["strategies"]] == [
        s["shortfall_bps"] for s in res["strategies"]
    ]


def test_exec_config_validation():
    assert ExecConfig(side="HOLD").validate()
    assert ExecConfig(total_qty=10).validate()
    assert ExecConfig(regimes=["stormy"]).validate()
    assert ExecConfig().validate() is None
