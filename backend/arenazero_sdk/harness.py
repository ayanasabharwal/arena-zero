"""Offline harness: run an SDK agent in a simulated market on your own machine.

    python -m arenazero_sdk.harness examples/my_agent.py
    python -m arenazero_sdk.harness examples/my_agent.py --scenario flash_crash --seed 3

The agent gets the same observations and goes through the same gateway code as a live agent, so
what works here works against a real session. Runs are deterministic: same seed, same result.

Security note: this runs your agent's Python code in-process with full access to your machine.
Only run agent files you wrote or trust. The server never executes uploaded code; remote agents
only act through the HTTP gateway.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from arenazero_sdk import Agent, load_agent

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `app` importable

from app.api import gateway
from app.bots.base import AccountSnapshot, Action, Bot, BotInfo, MarketSnapshot
from app.engine.session import BotSpec, Session, SessionConfig

POPULATION = (("liquidity", 2), ("noise", 3), ("momentum", 1), ("meanrev", 1), ("book_reader", 1))


class SDKBot(Bot):
    """Adapter: lets the session's clock drive an SDK agent through the gateway functions."""

    info = BotInfo(type="sdk_agent", label="SDK agent", honest=True, defaults={})

    def __init__(self, pid: str, agent: Agent, session: Session) -> None:
        super().__init__(pid, seed=0, params={})
        self.agent = agent
        self.session = session
        self.every = max(1, round(agent.interval_s * 1000 / session.config.tick_ms))
        self.started = False
        self.errors: list[str] = []
        self.max_orders_per_tick = 0  # actions are applied directly through the gateway

    def on_tick(self, market: MarketSnapshot, me: AccountSnapshot) -> list[Action]:
        s = self.session
        if not self.started:
            self.started = True
            self.agent.on_start(gateway.observe(s, self.participant_id))
        if market.tick % self.every:
            return []
        obs = gateway.observe(s, self.participant_id)
        try:
            actions = list(self.agent.decide(obs) or [])
        except Exception as exc:  # an agent bug shouldn't crash the market
            self.errors.append(f"t={s.clock_ms / 1000:.1f}s {type(exc).__name__}: {exc}")
            return []
        results = gateway.apply_actions(s, self.participant_id, actions)
        try:
            self.agent.on_result(actions, results)
        except Exception as exc:
            self.errors.append(f"on_result: {type(exc).__name__}: {exc}")
        return []


def attach_sdk_agent(session: Session, path_or_agent: str | Agent, name: str | None = None) -> str:
    """Add an SDK agent to a session that hasn't started; returns its participant id."""
    agent = load_agent(path_or_agent) if isinstance(path_or_agent, str) else path_or_agent
    acc = session.join_agent(name or agent.name)
    session.bots.append(SDKBot(acc.participant_id, agent, session))
    return acc.participant_id


def run_local(
    agent: str | Agent,
    scenario: str = "baseline",
    seed: int = 1,
    duration_s: int = 120,
    regime: str = "normal",
) -> tuple[Session, str]:
    """Run one offline market with the agent in it."""
    config = SessionConfig(
        name="SDK harness",
        duration_s=duration_s,
        regime=regime,
        bots=[BotSpec(t, n) for t, n in POPULATION],
        seed=seed,
        scenario=scenario,
    )
    session = Session(config)
    pid = attach_sdk_agent(session, agent)
    session.run_to_end()
    return session, pid


def main(argv: list[str] | None = None) -> int:
    from app.lab.scorecard import scorecard

    ap = argparse.ArgumentParser(description="Run an SDK agent offline and print its report card")
    ap.add_argument("agent", help="path to a Python file defining a arenazero_sdk.Agent")
    ap.add_argument("--scenario", default="baseline")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--regime", default="normal", choices=["calm", "normal", "volatile"])
    args = ap.parse_args(argv)
    session, pid = run_local(args.agent, args.scenario, args.seed, args.duration, args.regime)
    bot = next(b for b in session.bots if isinstance(b, SDKBot))
    card = scorecard(session, pid)
    rank = next(i for i, r in enumerate(session.leaderboard(), 1) if r["participant_id"] == pid)
    print(
        f"{card['display_name']}: scenario={args.scenario} seed={args.seed} "
        f"duration={args.duration}s  rank {rank}/{len(session.leaderboard())}\n"
    )
    for dim, metrics in card["dimensions"].items():
        print(dim.upper())
        for m in metrics:
            v = m["value"]
            print(f"  {m['label']:<42} {v if v is not None else '-'} {m['unit']}")
    if bot.errors:
        print(f"\n{len(bot.errors)} error(s) in your agent, first: {bot.errors[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
