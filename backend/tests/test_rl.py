"""Milestone 13: the Q-learning market maker."""

from __future__ import annotations

import json

from app.bots.rl_maker import ACTIONS, N_STATES, TABLES, describe_state, state_index
from app.engine.matching import check_invariants
from app.engine.session import BotSpec, Session, SessionConfig
from app.lab.rl import RLConfig, policy_view, run_rl_lab, save_rl


def test_state_space_covers_every_index():
    seen = {
        state_index(inv, spread, obi, trend)
        for inv in (-300, -100, 0, 100, 300)
        for spread in (1, 2, 5)
        for obi in (-0.5, 0.0, 0.5)
        for trend in (-3.0, 0.0, 3.0)
    }
    assert seen == set(range(N_STATES))
    assert describe_state(state_index(0, 1, 0.0, 0.0)) == {
        "inventory": "near flat",
        "spread": "1 tick",
        "book": "balanced",
        "trend": "flat",
    }


def test_rl_maker_learns_and_quotes():
    TABLES["t"] = [[0.0] * len(ACTIONS) for _ in range(N_STATES)]
    s = Session(
        SessionConfig(
            duration_s=40,
            seed=2,
            bots=[
                BotSpec("liquidity", 2),
                BotSpec("noise", 3),
                BotSpec("rl_maker", 1, {"table": "t", "learn": True, "epsilon": 0.5}),
            ],
        )
    )
    s.run_to_end()
    assert any(any(row) for row in TABLES.pop("t"))
    assert s.engine.accounts["rl_maker-1"].fills > 0
    assert check_invariants(s.engine) == []
    # the config written to the event log only names the table
    assert s.config.to_dict()["bots"][-1]["params"]["table"] == "t"


def test_frozen_default_table_does_not_learn():
    s = Session(
        SessionConfig(
            duration_s=20,
            seed=2,
            bots=[BotSpec("liquidity", 2), BotSpec("noise", 3), BotSpec("rl_maker", 1)],
        )
    )
    bot = s.bots[-1]
    before = json.dumps(bot.q)
    s.run_to_end()
    assert json.dumps(bot.q) == before


def test_small_rl_lab(tmp_path):
    cfg = RLConfig(episodes=10, episode_s=20, test_seeds=1, test_s=30, validation_seeds=1)
    res = run_rl_lab(cfg)
    assert len(res["curve"]) == 10
    assert [v["episode"] for v in res["validation"]] == [0, 10]
    assert set(res["test"]["contenders"]) == {"rl", "random", "rule", "ai"}
    for c in res["test"]["contenders"].values():
        assert set(c["by_regime"]) == {"normal", "volatile"}
    assert abs(sum(res["test"]["action_share"].values()) - 1) < 1e-6
    assert res["policy"] == policy_view(res["table"])
    save_rl(res, lab_dir=tmp_path, promote=True)
    assert (tmp_path / "rl_table_latest.json").exists()
    assert not TABLES  # temporary tables are cleaned up


def test_rl_config_validation():
    assert RLConfig(episodes=1).validate()
    assert RLConfig(train_regime="stormy").validate()
    assert RLConfig().validate() is None
