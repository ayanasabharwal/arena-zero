"""RL baselines: train a Q-learning market maker, then test it on markets it has
never seen, next to the rule-based market maker, the AI market maker (mock) and an untrained
(random) policy, all in identical markets.

Training uses one regime (normal by default) and training seeds. The test uses different seeds,
and also a regime it never trained in (volatile), to show whether what it learned generalises.
"""

from __future__ import annotations

import json
import random
import statistics
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.bots.rl_maker import (
    ACTIONS,
    LATEST_TABLE_PATH,
    N_STATES,
    TABLES,
    RLMaker,
    describe_state,
    empty_table,
)
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.lab.scorecard import flat, scorecard
from app.surveillance.adaptive import LAB_DIR

POPULATION = (
    ("liquidity", 2),
    ("noise", 3),
    ("momentum", 1),
    ("meanrev", 1),
    ("book_reader", 1),
    ("value", 1),
)
METRICS = (
    "pnl",
    "max_drawdown",
    "peak_inventory",
    "mean_inventory",
    "spread_capture",
    "adverse_selection",
    "fills",
)


@dataclass
class RLConfig:
    """Training and test settings."""

    episodes: int = 160
    episode_s: int = 60
    train_regime: str = "normal"
    test_regimes: list[str] = field(default_factory=lambda: ["normal", "volatile"])
    test_seeds: int = 6
    test_s: int = 120
    epsilon_start: float = 0.4
    epsilon_end: float = 0.02
    alpha: float = 0.1
    gamma: float = 0.9
    inventory_penalty: float = 0.002
    eval_every: int = 20
    validation_seeds: int = 3
    seed: int = 31

    def validate(self) -> str | None:
        """Return a problem, or None."""
        if not 10 <= self.episodes <= 2000:
            return "episodes must be 10-2000"
        if not 20 <= self.episode_s <= 300:
            return "episode_s must be 20-300"
        if not 1 <= self.test_seeds <= 30:
            return "test_seeds must be 1-30"
        regimes = ("calm", "normal", "volatile")
        if self.train_regime not in regimes or any(r not in regimes for r in self.test_regimes):
            return "regimes must be calm, normal or volatile"
        return None


def _session(
    seed: int, regime: str, duration: int, extra: list[BotSpec], llm: bool = False
) -> Session:
    bots = [BotSpec(t, n) for t, n in POPULATION] + extra
    return Session(
        SessionConfig(
            name="RL lab",
            duration_s=duration,
            regime=regime,
            bots=bots,
            seed=seed,
            llm_agents=[AgentSpec()] if llm else [],
        )
    )


def validate_policy(table: list[list[float]], cfg: RLConfig) -> float:
    """Mean P&L of the current greedy policy on fixed validation markets (never trained on)."""
    name = f"val-{uuid.uuid4().hex[:6]}"
    TABLES[name] = [row[:] for row in table]
    pnl = []
    for i in range(cfg.validation_seeds):
        s = _session(
            3000 + cfg.seed * 10_000 + i,
            cfg.train_regime,
            cfg.episode_s,
            [BotSpec("rl_maker", 1, {"table": name})],
        )
        s.run_to_end()
        pnl.append(float(s.engine.accounts["rl_maker-1"].total_pnl(s.engine.mark_price())) / 100)
    TABLES.pop(name, None)
    return round(statistics.mean(pnl), 3)


def train(
    cfg: RLConfig, say: Callable[[float, str], None], weight: float
) -> tuple[list[list[float]], list[dict], list[dict]]:
    """Q-learning over ``cfg.episodes`` training markets. Returns the table, the per-episode curve
    and a validation curve (greedy policy on fixed held-out markets every ``eval_every``)."""
    name = f"train-{uuid.uuid4().hex[:6]}"
    TABLES[name] = empty_table()
    curve = []
    validation = [{"episode": 0, "pnl": validate_policy(TABLES[name], cfg)}]
    for ep in range(cfg.episodes):
        frac = ep / max(1, cfg.episodes - 1)
        eps = cfg.epsilon_start + (cfg.epsilon_end - cfg.epsilon_start) * frac
        params = {
            "table": name,
            "learn": True,
            "epsilon": eps,
            "alpha": cfg.alpha,
            "gamma": cfg.gamma,
            "inventory_penalty": cfg.inventory_penalty,
        }
        s = _session(
            1000 + cfg.seed * 10_000 + ep,
            cfg.train_regime,
            cfg.episode_s,
            [BotSpec("rl_maker", 1, params)],
        )
        s.run_to_end()
        bot = next(b for b in s.bots if isinstance(b, RLMaker))
        acc = s.engine.accounts[bot.participant_id]
        curve.append(
            {
                "episode": ep + 1,
                "epsilon": round(eps, 4),
                "reward": round(sum(bot.rewards), 3),
                "pnl": round(float(acc.total_pnl(s.engine.mark_price())) / 100, 3),
                "peak_inventory": max(
                    (abs(h["pos"].get(bot.participant_id, 0)) for h in s.pnl_history), default=0
                ),
            }
        )
        if (ep + 1) % cfg.eval_every == 0 or ep + 1 == cfg.episodes:
            validation.append({"episode": ep + 1, "pnl": validate_policy(TABLES[name], cfg)})
        if (ep + 1) % 5 == 0 or ep + 1 == cfg.episodes:
            say(weight * (ep + 1) / cfg.episodes, f"Training episode {ep + 1}/{cfg.episodes}")
    table = TABLES.pop(name)
    return table, curve, validation


def evaluate(
    table: list[list[float]], cfg: RLConfig, say: Callable[[float, str], None], w0: float
) -> dict:
    """Test the frozen policy against baselines on held-out seeds."""
    frozen = f"frozen-{uuid.uuid4().hex[:6]}"
    TABLES[frozen] = [row[:] for row in table]
    rand = f"random-{uuid.uuid4().hex[:6]}"
    TABLES[rand] = empty_table()
    contenders = {
        "rl": (
            "RL market maker (trained)",
            [BotSpec("rl_maker", 1, {"table": frozen})],
            False,
            "rl_maker-1",
        ),
        "random": (
            "Untrained policy (random actions)",
            [BotSpec("rl_maker", 1, {"table": rand, "learn": True, "epsilon": 1.0, "alpha": 0.0})],
            False,
            "rl_maker-1",
        ),
        "rule": ("Rule-based market maker", [BotSpec("liquidity", 1)], False, "liquidity-3"),
        "ai": ("AI market maker (mock)", [], True, "ai-market-maker-1"),
    }
    results: dict = {k: {"label": v[0], "by_regime": {}} for k, v in contenders.items()}
    policy_counts = [0] * len(ACTIONS)
    total = len(cfg.test_regimes) * cfg.test_seeds * len(contenders)
    done = 0
    rng = random.Random(cfg.seed)
    for regime in cfg.test_regimes:
        rows: dict[str, list[dict]] = {k: [] for k in contenders}
        for i in range(cfg.test_seeds):
            seed = 5000 + cfg.seed * 10_000 + i
            for key, (_, extra, llm, pid) in contenders.items():
                s = _session(
                    seed,
                    regime,
                    cfg.test_s,
                    [BotSpec(b.type, b.count, dict(b.params)) for b in extra],
                    llm,
                )
                s.run_to_end()
                rows[key].append(flat(scorecard(s, pid)))
                if key == "rl":
                    bot = next(b for b in s.bots if isinstance(b, RLMaker))
                    policy_counts = [
                        a + b for a, b in zip(policy_counts, bot.action_counts, strict=True)
                    ]
                done += 1
                say(w0 + (1 - w0) * done / total, f"Testing {regime} market {i + 1}")
        for key in contenders:
            summary = {}
            for m in METRICS:
                vals = [r[m] for r in rows[key] if m in r]
                if not vals:
                    continue
                boots = sorted(statistics.mean(rng.choices(vals, k=len(vals))) for _ in range(300))
                summary[m] = {
                    "mean": round(statistics.mean(vals), 4),
                    "ci": [round(boots[7], 4), round(boots[292], 4)] if len(vals) > 1 else None,
                    "n": len(vals),
                }
            results[key]["by_regime"][regime] = summary
    TABLES.pop(frozen, None)
    TABLES.pop(rand, None)
    total_actions = sum(policy_counts) or 1
    return {
        "contenders": results,
        "action_share": {
            ACTIONS[i]: round(c / total_actions, 4) for i, c in enumerate(policy_counts)
        },
    }


def policy_view(table: list[list[float]]) -> list[dict]:
    """Greedy action in every state the agent actually learned something about."""
    out = []
    for s in range(N_STATES):
        row = table[s]
        if not any(row):
            continue
        best = max(range(len(ACTIONS)), key=lambda a: row[a])
        out.append({**describe_state(s), "action": ACTIONS[best], "value": round(row[best], 4)})
    return out


def run_rl_lab(cfg: RLConfig, progress: Callable[[float, str], None] | None = None) -> dict:
    """Train, then test."""
    problem = cfg.validate()
    if problem:
        raise ValueError(problem)
    say = progress or (lambda _f, _m: None)
    started = time.time()
    train_share = 0.6
    table, curve, validation = train(cfg, say, train_share)
    test = evaluate(table, cfg, say, train_share)
    visited = sum(1 for row in table if any(row))
    return {
        "kind": "rl",
        "created_wall": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": round(time.time() - started, 1),
        "config": asdict(cfg),
        "method": "Tabular Q-learning (135 states x 6 actions, epsilon-greedy, no neural network)",
        "actions": list(ACTIONS),
        "curve": curve,
        "validation": validation,
        "test": test,
        "states_visited": visited,
        "n_states": N_STATES,
        "policy": policy_view(table),
        "table": table,
        "notes": [
            f"Trained on {cfg.episodes} markets of {cfg.episode_s}s in the {cfg.train_regime} "
            "regime; tested on different seeds, including regimes it never trained in.",
            "The learning curve scores the frozen greedy policy every "
            f"{cfg.eval_every} episodes on the same {cfg.validation_seeds} validation markets "
            "(never trained on). Per-episode training reward is mostly market noise.",
            "Reward each second = change in marked-to-market P&L minus "
            f"{cfg.inventory_penalty} per share of inventory held (a risk charge).",
            "All four contenders face identical markets (same seeds); each runs in its own copy "
            "of the market so they don't trade against each other.",
            "This is tabular Q-learning, small enough to train in about a minute without a "
            "deep-learning library. PPO and DQN would need one and are not included.",
        ],
    }


def save_rl(results: dict, lab_dir: Path = LAB_DIR, promote: bool = False) -> Path:
    """Write the results; with ``promote`` the trained table becomes the one live sessions use."""
    target = LATEST_TABLE_PATH if lab_dir == LAB_DIR else lab_dir / "rl_table_latest.json"
    lab_dir.mkdir(parents=True, exist_ok=True)
    path = lab_dir / f"rl-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=1))
    (lab_dir / "rl_latest.json").write_text(json.dumps(results, indent=1))
    if promote:
        target.write_text(json.dumps({"q": results["table"], "trained": results["created_wall"]}))
    return path
