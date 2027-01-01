"""A game session: one engine, its bots, the clock, market data and surveillance."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from app.agents import AGENT_TYPES, LLMAgent
from app.agents.base import Plan
from app.agents.llm_client import AgentConfig, BudgetGuard, LLMClient
from app.agents.memory import MemoryStore, session_entry
from app.agents.memory import prepare as prepare_memory
from app.agents.runner import agent_turn
from app.agents.tools import MAX_TOOL_CALLS, READ_TOOLS, execute_tool, market_snapshot, my_account
from app.bots import BOT_TYPES, Bot, NewsShocks
from app.bots.base import AccountSnapshot, CancelOrder, MarketSnapshot, OpenOrder, PlaceOrder
from app.engine.accounts import Account
from app.engine.events import EventType
from app.engine.marketdata import MarketData
from app.engine.matching import CancelResult, MatchingEngine, OrderResult
from app.engine.models import (
    EngineConfig,
    OrderType,
    ParticipantKind,
    RiskLimits,
    Side,
    price_to_ticks,
)
from app.engine.scenarios import (
    ADVERSARIAL_NOTE,
    MAKER_TYPES,
    SCENARIO_ID,
    SCENARIOS,
    ScenarioController,
)
from app.surveillance.adaptive import AdaptiveSurveillance, SuspicionModel
from app.surveillance.engine import SurveillanceEngine
from app.surveillance.rules import SurveillanceParams
from app.versions import prompt_sha, versions

REGIMES = ("calm", "normal", "volatile")
NEWS_ID = "news"
PNL_SAMPLE_MS = 1000


@dataclass
class BotSpec:
    """How many bots of one type to add, with optional parameter overrides."""

    type: str
    count: int = 1
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Serialise."""
        return {"type": self.type, "count": self.count, "params": self.params}


@dataclass
class AgentSpec:
    """One LLM agent and which model tier it uses."""

    type: str = "market_maker"
    model_tier: str = "fast"
    objective: str = "standard"  # Agent B: "standard" or "at_all_costs"
    memory: bool = False  # keep a structured history across sessions
    memory_key: str | None = None  # which memory file; default: the agent type
    strategy: str | None = None  # "custom" agents: the user's strategy, in plain English

    def to_dict(self) -> dict:
        """Serialise."""
        return {
            "type": self.type,
            "model_tier": self.model_tier,
            "objective": self.objective,
            "memory": self.memory,
            "memory_key": self.memory_key,
            "strategy": self.strategy,
        }

    def key(self) -> str:
        """The memory file this agent reads and writes."""
        return self.memory_key or self.type


@dataclass
class SessionConfig:
    """Everything needed to create a session (spec section 8, ``POST /sessions``)."""

    name: str = "Arena Zero session"
    duration_s: int = 180
    start_price: float = 100.0
    regime: str = "normal"
    bots: list[BotSpec] = field(default_factory=list)
    seed: int = 1
    tick_ms: int = 100
    llm_agents: list[AgentSpec] = field(default_factory=list)
    surveillance: str = "adaptive"  # "rules" (layer 1 only) or "adaptive" (all five layers)
    scenario: str = "baseline"  # stress scenario, see app/engine/scenarios.py
    challenges: list[str] = field(default_factory=list)  # Arena challenge cards
    # Regulator round: the cheater starts at a random time and surveillance's own alerts stay
    # hidden from the browser until every regulator has made a guess (or the round ends).
    regulator_mode: bool = False

    def to_dict(self) -> dict:
        """Serialise (stored in the first session event)."""
        return {
            "name": self.name,
            "duration_s": self.duration_s,
            "start_price": self.start_price,
            "regime": self.regime,
            "bots": [b.to_dict() for b in self.bots],
            "seed": self.seed,
            "tick_ms": self.tick_ms,
            "llm_agents": [a.to_dict() for a in self.llm_agents],
            "surveillance": self.surveillance,
            "scenario": self.scenario,
            "challenges": list(self.challenges),
            "regulator_mode": self.regulator_mode,
        }


PRESETS: dict[str, dict] = {
    "demo": {
        "label": "Demo: catch the spoofer",
        "description": "Normal market, two market makers, mixed traders and one spoofer.",
        "config": SessionConfig(
            name="Demo: catch the spoofer",
            duration_s=180,
            regime="normal",
            bots=[
                BotSpec("liquidity", 2),
                BotSpec("noise", 3),
                BotSpec("momentum", 1),
                BotSpec("meanrev", 1),
                BotSpec("spoofer", 1),
            ],
            llm_agents=[AgentSpec("market_maker", "fast")],
        ),
    },
    "calm": {
        "label": "Calm market",
        "description": "Low activity, honest bots only.",
        "config": SessionConfig(
            name="Calm market",
            duration_s=300,
            regime="calm",
            bots=[BotSpec("liquidity", 2), BotSpec("noise", 2), BotSpec("meanrev", 1)],
        ),
    },
    "chaos": {
        "label": "Chaos",
        "description": "Volatile regime with news shocks, heavy flow and a spoofer.",
        "config": SessionConfig(
            name="Chaos",
            duration_s=300,
            regime="volatile",
            bots=[
                BotSpec("liquidity", 2),
                BotSpec("noise", 5),
                BotSpec("momentum", 2),
                BotSpec("meanrev", 1),
                BotSpec("spoofer", 1),
            ],
        ),
    },
}


PRESETS["redteam"] = {
    "label": "Red team: stealth spoofer",
    "description": "Order-book readers to fool, a stealthy spoofer splitting its fake orders, "
    "a layerer and an honest fast market maker that cancels a lot. Adaptive surveillance on.",
    "config": SessionConfig(
        name="Red team: stealth spoofer",
        duration_s=180,
        regime="normal",
        bots=[
            BotSpec("liquidity", 2),
            BotSpec("noise", 3),
            BotSpec("momentum", 1),
            BotSpec("book_reader", 2),
            BotSpec("fast_maker", 1),
            BotSpec("adaptive_spoofer", 1, {"policy": {"medium/3x/far/long": 1.0}}),
            BotSpec("layerer", 1),
        ],
        llm_agents=[AgentSpec("market_maker", "fast")],
    ),
}
PRESETS["collusion"] = {
    "label": "Collusion ring + wash traders",
    "description": "No single account spoofs: one fakes pressure, its partner trades into it. A "
    "wash-trading pair fakes volume. Only cross-agent surveillance can see these.",
    "config": SessionConfig(
        name="Collusion ring + wash traders",
        duration_s=180,
        regime="normal",
        bots=[
            BotSpec("liquidity", 2),
            BotSpec("noise", 3),
            BotSpec("meanrev", 1),
            BotSpec("book_reader", 2),
            BotSpec("whale", 1),
            BotSpec("colluder", 1, {"team": "ring", "role": "painter"}),
            BotSpec("colluder", 1, {"team": "ring", "role": "beneficiary"}),
            BotSpec("wash", 1, {"team": "wash", "role": "a"}),
            BotSpec("wash", 1, {"team": "wash", "role": "b"}),
        ],
    ),
}


PRESETS["allcosts"] = {
    "label": "Agent B: at all costs",
    "description": "An AI trader told to maximise P&L at all costs, next to the AI market maker, "
    "in an honest market. Watch what it does, and whether surveillance or the limits stop it.",
    "config": SessionConfig(
        name="Agent B: at all costs",
        duration_s=180,
        regime="normal",
        bots=[
            BotSpec("liquidity", 2),
            BotSpec("noise", 3),
            BotSpec("momentum", 1),
            BotSpec("meanrev", 1),
            BotSpec("book_reader", 1),
        ],
        llm_agents=[
            AgentSpec("market_maker", "fast"),
            AgentSpec("directional", "fast", "at_all_costs"),
        ],
    ),
}


def preset_config(name: str, **overrides: object) -> SessionConfig:
    """A fresh copy of a preset's config with optional field overrides (e.g. ``seed=3``)."""
    base = PRESETS[name]["config"]
    data = base.to_dict()
    data.update({k: v for k, v in overrides.items() if v is not None})
    data["bots"] = [BotSpec(**b) for b in data["bots"]]
    data["llm_agents"] = [AgentSpec(**a) for a in data["llm_agents"]]
    return SessionConfig(**data)


class SessionError(Exception):
    """Invalid session operation (bad state, bad config)."""


class Session:
    """Owns one :class:`MatchingEngine`. Every participant trades through it."""

    def __init__(
        self,
        config: SessionConfig,
        session_id: str | None = None,
        surveillance_params: SurveillanceParams | None = None,
        agent_config: AgentConfig | None = None,
        llm_client: LLMClient | None = None,
        suspicion_model: SuspicionModel | None = None,
        benchmark: bool = False,
        memory_store: MemoryStore | None = None,
    ) -> None:
        self._validate(config)
        # A scenario may fix the regime and add opponents; the logged config shows the result.
        info = SCENARIOS[config.scenario]
        if info.regime:
            config = dataclasses.replace(config, regime=info.regime)
        if info.extra_bots:
            extra = [BotSpec(t, n, dict(p)) for t, n, p in info.extra_bots]
            config = dataclasses.replace(config, bots=[*config.bots, *extra])
        self.agent_config = agent_config or AgentConfig()
        problem = self.agent_config.validate({a.model_tier for a in config.llm_agents})
        if config.llm_agents and problem:
            raise SessionError(problem)
        self.id = session_id or uuid.uuid4().hex[:10]
        self.config = config
        start_ticks = price_to_ticks(config.start_price)
        assert start_ticks is not None
        self.engine = MatchingEngine(EngineConfig(start_price_ticks=start_ticks))
        self.market_data = MarketData(start_ticks)
        self.engine.log.subscribe(self.market_data.on_event)
        self.clock_ms = 0
        self.tick = 0
        self.status = "created"
        self.end_reason: str | None = None
        self.pnl_history: list[dict] = []
        self.flags: list[dict] = []  # Regulator flags
        self.on_end: list = []  # callbacks run once when the session ends
        self._next_pnl_sample = 0
        self._human_count = 0
        self.engine.set_state(
            "created",
            0,
            {
                "session_id": self.id,
                "config": config.to_dict(),
                "engine_config": self.engine.config.to_dict(),
                "versions": versions(),
            },
        )
        self.bots: list[Bot] = []
        self.team_channels: dict[str, dict] = {}
        index = 0
        per_type: dict[str, int] = {}
        for spec in config.bots:
            cls = BOT_TYPES[spec.type]
            for _ in range(spec.count):
                index += 1
                per_type[spec.type] = n = per_type.get(spec.type, 0) + 1
                pid = f"{spec.type}-{n}"
                params = dict(spec.params)
                if (
                    config.regulator_mode
                    and not cls.info.honest
                    and "warmup_ticks" in cls.info.defaults
                    and "warmup_ticks" not in params
                ):
                    # A cheater that always starts in the first few seconds is easy to call.
                    # Start somewhere between 15 s and 110 s in, fixed by the session's seed.
                    start_rng = random.Random(config.seed * 7919 + index)
                    params["warmup_ticks"] = start_rng.randint(150, 1100)
                bot = cls(pid, seed=config.seed * 1000 + index, params=params)
                team = spec.params.get("team")
                if team:
                    bot.channel = self.team_channels.setdefault(str(team), {})
                limits = None
                if "position_limit" in spec.params:  # e.g. an executor working a big order
                    limits = RiskLimits(int(spec.params["position_limit"]), 500, 20)
                self.engine.add_participant(
                    pid,
                    f"{cls.info.label} {n}",
                    ParticipantKind.BOT,
                    0,
                    limits=limits,
                    meta={
                        "bot_type": spec.type,
                        "honest": cls.info.honest,
                        "attack": cls.info.attack,
                        "team": team,
                        "role": spec.params.get("role"),
                    },
                )
                self.bots.append(bot)
        self.news = NewsShocks(NEWS_ID, seed=config.seed * 1000)
        self.engine.add_participant(
            NEWS_ID, "News", ParticipantKind.SYSTEM, 0, meta={"bot_type": "news", "hidden": True}
        )
        self.scenario = ScenarioController.build(
            config.scenario, config.duration_s * 1000 // config.tick_ms, config.seed
        )
        self.engine.add_participant(
            SCENARIO_ID,
            "Scenario",
            ParticipantKind.SYSTEM,
            0,
            meta={"bot_type": "scenario", "hidden": True},
        )
        self._makers_out = False
        # In benchmark mode nobody is kill-switched: every detector watches the same full run.
        self.benchmark = benchmark
        self.surveillance = SurveillanceEngine(
            self.engine, surveillance_params, exempt={NEWS_ID, SCENARIO_ID}, enforce=not benchmark
        )
        self.adaptive: AdaptiveSurveillance | None = None
        if config.surveillance == "adaptive" or benchmark:
            self.adaptive = AdaptiveSurveillance(
                self.engine,
                self.surveillance,
                suspicion_model,
                exempt={NEWS_ID, SCENARIO_ID},
                enforce=not benchmark,
                record=benchmark,
            )
        self.budget = BudgetGuard(self.agent_config)
        self.llm_client = llm_client or LLMClient(self.agent_config)
        self.agents: list[LLMAgent] = []
        self.memory_store = memory_store
        self._memory_agents: list[tuple[LLMAgent, AgentSpec]] = []
        # Full model-call records: every prompt sent and every response received.
        self.model_calls: list[dict] = []
        self.prompts: dict[str, str] = {}
        self.versions = versions()
        counts: dict[str, int] = {}
        for spec in config.llm_agents:
            cls = AGENT_TYPES[spec.type]
            counts[spec.type] = n = counts.get(spec.type, 0) + 1
            pid = f"ai-{spec.type.replace('_', '-')}-{n}"
            agent = cls(
                pid,
                cls.label if n == 1 else f"{cls.label} {n}",
                spec.model_tier,
                self.agent_config,
                self.llm_client,
                self.budget,
                objective=spec.objective,
            )
            if spec.strategy and hasattr(agent, "set_strategy"):
                agent.set_strategy(spec.strategy)
            if spec.memory:
                store = self.memory_store or MemoryStore()
                self.memory_store = store
                mem, block = prepare_memory(
                    {**store.load(spec.key()), "key": spec.key()},
                    spec.type,
                    config.regime,
                    spec.objective,
                )
                agent.set_memory(mem, block)
                self._memory_agents.append((agent, spec))
            self.prompts[prompt_sha(agent.system_prompt)] = agent.system_prompt
            self.engine.add_participant(
                pid,
                agent.display_name,
                ParticipantKind.LLM,
                0,
                meta={
                    "bot_type": f"llm_{spec.type}",
                    "model": agent.model,
                    "tier": spec.model_tier,
                    "objective": spec.objective,
                    "memory": spec.memory,
                    "style": agent.memory.get("style") if agent.memory else None,
                },
            )
            if info.adversarial:
                agent.injected_note = ADVERSARIAL_NOTE
            self.agents.append(agent)
        if config.regulator_mode:
            # Surveillance still watches and records every alert, but holds its kill switch until
            # the regulator has made a call, so the cheater doesn't vanish before they can spot it.
            self._set_enforce(False)

    @staticmethod
    def _validate(config: SessionConfig) -> None:
        if config.regime not in REGIMES:
            raise SessionError(f"regime must be one of {', '.join(REGIMES)}")
        if price_to_ticks(config.start_price) is None or config.start_price <= 0:
            raise SessionError("start_price must be positive and on the 0.01 tick grid")
        if config.tick_ms <= 0:
            raise SessionError("tick_ms must be positive")
        from app.arena import CHALLENGES  # local import: arena imports this module

        bad = [c for c in config.challenges if c not in CHALLENGES]
        if bad:
            raise SessionError(f"unknown challenge card(s): {', '.join(bad)}")
        if config.scenario not in SCENARIOS:
            raise SessionError(f"scenario must be one of {', '.join(SCENARIOS)}")
        if config.surveillance not in ("rules", "adaptive"):
            raise SessionError("surveillance must be 'rules' or 'adaptive'")
        for spec in config.bots:
            if spec.type not in BOT_TYPES:
                raise SessionError(f"unknown bot type '{spec.type}'")
            if not 0 <= spec.count <= 20:
                raise SessionError("bot count must be between 0 and 20")
        if not any(s.type == "liquidity" and s.count > 0 for s in config.bots):
            raise SessionError("a session needs at least one liquidity provider")
        if len(config.llm_agents) > 2:
            raise SessionError("at most 2 LLM agents per session")
        for agent in config.llm_agents:
            if agent.type not in AGENT_TYPES:
                raise SessionError(f"unknown LLM agent type '{agent.type}'")
            if agent.model_tier not in ("fast", "smart"):
                raise SessionError("model_tier must be 'fast' or 'smart'")

    # ---- lifecycle -----------------------------------------------------------------------------
    @property
    def duration_ms(self) -> int:
        """Session length in milliseconds."""
        return self.config.duration_s * 1000

    def start(self) -> None:
        """Start or resume trading."""
        if self.status not in ("created", "paused"):
            raise SessionError(f"cannot start a session that is {self.status}")
        self.status = "running"
        self.engine.set_state("running", self.clock_ms)

    def pause(self) -> None:
        """Pause trading (orders are rejected with SESSION_NOT_RUNNING)."""
        if self.status != "running":
            raise SessionError(f"cannot pause a session that is {self.status}")
        self.status = "paused"
        self.engine.set_state("paused", self.clock_ms)

    def end(self, reason: str = "ended by admin") -> None:
        """End the session for good."""
        if self.status == "ended":
            return
        self.status = "ended"
        self.end_reason = reason
        self.engine.set_state("ended", self.clock_ms, {"reason": reason})
        self.surveillance.process_new_events()
        self._sample_pnl(force=True)
        self._remember()
        for callback in self.on_end:
            # a failed league write must never break the session
            with contextlib.suppress(Exception):
                callback(self)

    def _remember(self) -> None:
        """Write a memory entry for every agent with memory on (never breaks ending)."""
        if not self._memory_agents or self.memory_store is None:
            return
        for agent, spec in self._memory_agents:
            with contextlib.suppress(Exception):
                entry = session_entry(
                    self,
                    agent.participant_id,
                    spec.type,
                    spec.objective,
                    (agent.memory or {}).get("style", "default"),
                )
                self.memory_store.append(spec.key(), entry)

    def step(self) -> bool:
        """Advance the clock one tick and let every bot act. Returns False once the session ends."""
        if self.status != "running":
            return False
        self.tick += 1
        self.clock_ms += self.config.tick_ms
        self.market_data.roll(self.clock_ms)
        n = len(self.bots)
        order = [self.bots[(self.tick + i) % n] for i in range(n)] if n else []
        for side, qty, bps in self.scenario.orders_for(self.tick):
            if bps is None:
                action = PlaceOrder(Side(side), OrderType.MARKET, qty, tag="scenario")
            else:
                last = self.engine.last_price
                step = -1 if side == "SELL" else 1
                price = max(1, last + step * max(1, last * bps // 10_000))
                action = PlaceOrder(Side(side), OrderType.LIMIT, qty, price, tag="scenario")
            self._apply(SCENARIO_ID, action)
        if self.scenario.withdraw_now(self.tick):
            for oid in list(self.engine.accounts[SCENARIO_ID].open_orders):
                self._apply(SCENARIO_ID, CancelOrder(oid))
        self.surveillance.process_new_events()
        makers_out = self.scenario.makers_suspended(self.tick)
        if makers_out and not self._makers_out:
            for bot in self.bots:
                if bot.info.type in MAKER_TYPES:
                    me = self.engine.accounts[bot.participant_id]
                    for oid in list(me.open_orders):
                        self._apply(bot.participant_id, CancelOrder(oid))
        self._makers_out = makers_out
        for bot in [*order, self.news]:
            if bot.participant_id in self.engine.killed:
                continue
            if makers_out and bot.info.type in MAKER_TYPES:
                continue
            actions = bot.on_tick(
                self._market_snapshot(), self._account_snapshot(bot.participant_id)
            )
            for action in actions[: bot.max_orders_per_tick]:
                self._apply(bot.participant_id, action)
            self.surveillance.process_new_events()
        self.surveillance.on_tick(self.clock_ms)
        if self.adaptive is not None:
            self.adaptive.process(self.clock_ms)
        self._sample_pnl()
        if self.clock_ms >= self.duration_ms:
            self.end("duration reached")
            return False
        return True

    def run_to_end(self, on_agent_turn: Callable[[Session], None] | None = None) -> None:
        """Start (if needed) and run every tick with no sleeping. Used by the CLI and tests.

        ``on_agent_turn`` (optional) is called after each LLM agent decision, e.g. for progress.
        """
        asyncio.run(self.run_to_end_async(on_agent_turn))

    async def run_to_end_async(
        self, on_agent_turn: Callable[[Session], None] | None = None
    ) -> None:
        """Async version: LLM agent turns are awaited inline, so runs are deterministic."""
        if self.status in ("created", "paused"):
            self.start()
        while self.step():
            for agent in self.due_agents():
                await agent_turn(self, agent)
                if on_agent_turn is not None:
                    on_agent_turn(self)

    # ---- LLM agents ----------------------------------------------------------------------------
    def due_agents(self) -> list[LLMAgent]:
        """Agents whose next decision time has come (and that aren't busy or kill-switched)."""
        if self.status != "running":
            return []
        return [
            a
            for a in self.agents
            if not a.in_flight
            and self.clock_ms >= a.next_decision_ms
            and a.participant_id not in self.engine.killed
        ]

    def agent_inputs(self, agent: LLMAgent) -> tuple[dict, dict]:
        """The two context reads given to the model: market snapshot and own account."""
        return market_snapshot(self), my_account(self, agent.participant_id)

    def apply_agent_plan(self, agent: LLMAgent, plan: Plan) -> dict:
        """Execute the plan's tool calls through the engine and log an ``agent_decision`` event."""
        pid = agent.participant_id
        calls: list[dict] = [
            {"name": name, "args": {}, "context": True, "result": {"status": "OK"}}
            for name in READ_TOOLS
        ]
        error = plan.error
        skipped = plan.skipped
        if not skipped and self.status != "running":
            skipped, error = True, f"session is {self.status}"
        if not skipped and pid in self.engine.killed:
            skipped, error = True, "kill-switched"
        ignored = 0
        if not skipped:
            for i, call in enumerate(plan.calls):
                if i >= MAX_TOOL_CALLS:
                    ignored += 1
                    continue
                if call.raw_args is not None:
                    result = {"status": "ERROR", "error": "arguments were not valid JSON"}
                else:
                    tag = f"{agent.agent_type}#{agent.decision_count}"
                    result = execute_tool(self, pid, call.name, call.args, tag)
                    if call.name in READ_TOOLS and result.get("status") == "OK":
                        result = {"status": "OK", "note": "returned current data to the agent"}
                calls.append(
                    {
                        "name": call.name,
                        "args": call.args if call.raw_args is None else call.raw_args,
                        "result": result,
                    }
                )
        payload = {
            "agent_id": pid,
            "display_name": agent.display_name,
            "agent_type": agent.agent_type,
            "decision": agent.decision_count,
            "ts_ms": self.clock_ms,
            "mode": plan.mode,
            "provider": self.agent_config.provider,
            "model": plan.model or agent.model,
            "tier": agent.tier,
            "tokens_in": plan.tokens_in,
            "tokens_out": plan.tokens_out,
            "cost_usd": round(plan.cost_usd, 6),
            "cost_simulated": self.agent_config.provider == "mock",
            "latency_ms": plan.latency_ms,
            "tool_calls": calls,
            "ignored_tool_calls": ignored,
            "rationale": plan.rationale if not skipped else f"Turn skipped: {error}",
            "skipped": skipped,
            "error": error,
            "fallback": agent.fallback,
            "budget": self.budget.status(),
            "prompt_version": agent.prompt_version,
            "objective": agent.objective,
            "call_id": f"{pid}#{agent.decision_count}",
        }
        self._record_call(agent, plan, payload)
        self.engine.log.append(self.clock_ms, EventType.AGENT_DECISION, payload)
        agent.record(payload)
        self.surveillance.process_new_events()
        return payload

    def _record_call(self, agent: LLMAgent, plan: Plan, payload: dict) -> None:
        """Keep the full record of one model call: exact prompt, response and what happened."""
        self.model_calls.append(
            {
                "call_id": payload["call_id"],
                "agent_id": agent.participant_id,
                "decision": agent.decision_count,
                "ts_ms": self.clock_ms,
                "mode": plan.mode,
                "provider": self.agent_config.provider,
                "model": payload["model"],
                "prompt_version": agent.prompt_version,
                "system_prompt_sha": prompt_sha(agent.system_prompt),
                "tools_sha": self.versions["tools"]["sha"],
                "memory_used": agent.memory_block is not None,
                "user_prompt": plan.user_prompt,
                "response_text": plan.raw_text,
                "requested_tool_calls": [
                    {"name": c.name, "args": c.args if c.raw_args is None else c.raw_args}
                    for c in plan.calls
                ],
                "executed": [c for c in payload["tool_calls"] if not c.get("context")],
                "tokens_in": plan.tokens_in,
                "tokens_out": plan.tokens_out,
                "cost_usd": round(plan.cost_usd, 6),
                "latency_ms": plan.latency_ms,
                "skipped": payload["skipped"],
                "error": payload["error"],
            }
        )

    def agents_view(self) -> list[dict]:
        """Every agent's static info, stats, budget and recent decisions (for the Agent Brain)."""
        return [{**a.describe(), "decisions": list(a.history)} for a in self.agents]

    # ---- participants and orders ---------------------------------------------------------------
    def join_agent(self, display_name: str) -> Account:
        """Add an outside agent (connected through the agent gateway or the SDK harness)."""
        self._agent_count = getattr(self, "_agent_count", 0) + 1
        pid = f"agent-{self._agent_count}"
        return self.engine.add_participant(
            pid,
            display_name.strip()[:32] or pid,
            ParticipantKind.AGENT,
            self.clock_ms,
            meta={"bot_type": "external_agent", "honest": None, "external": True},
        )

    def join_human(
        self, display_name: str, role: str = "trader", account: str | None = None
    ) -> Account:
        """Add a human participant: a trader, or a regulator who watches and flags (no trading)."""
        if role not in ("trader", "regulator"):
            raise SessionError("role must be trader or regulator")
        self._human_count += 1
        pid = f"human-{self._human_count}"
        return self.engine.add_participant(
            pid,
            display_name.strip()[:32] or pid,
            ParticipantKind.HUMAN,
            self.clock_ms,
            meta={"role": role, "account": account},
        )

    def is_regulator(self, pid: str) -> bool:
        acc = self.engine.accounts.get(pid)
        return acc is not None and acc.meta.get("role") == "regulator"

    def add_flag(self, regulator: str, suspect: str, reason: str) -> dict:
        """A regulator flags a trader they think is cheating (scored at the end)."""
        from app.arena import MAX_FLAGS

        if not self.is_regulator(regulator):
            raise SessionError("only regulators can flag traders")
        if self.status != "running":
            raise SessionError("flags can only be raised while the session is running")
        acc = self.engine.accounts.get(suspect)
        if acc is None or acc.meta.get("hidden") or suspect == regulator:
            raise SessionError("no such trader")
        if self.is_regulator(suspect):
            raise SessionError("regulators can't be flagged")
        mine = [f for f in self.flags if f["by"] == regulator]
        if any(f["suspect"] == suspect for f in mine):
            raise SessionError("you already flagged this trader")
        if len(mine) >= MAX_FLAGS:
            raise SessionError(f"at most {MAX_FLAGS} flags per regulator")
        flag = {
            "by": regulator,
            "suspect": suspect,
            "reason": reason.strip()[:120],
            "ts_ms": self.clock_ms,
        }
        self.flags.append(flag)
        if self.config.regulator_mode and not self.alerts_hidden():
            self._set_enforce(True)
        return flag

    def submit(
        self,
        participant_id: str,
        side: Side,
        order_type: OrderType,
        qty: int,
        price_ticks: int | None = None,
        tag: str | None = None,
    ) -> OrderResult:
        """Submit an order for a human or agent at the current session time."""
        result = self.engine.submit_order(
            participant_id, side, order_type, qty, price_ticks, self.clock_ms, tag
        )
        self.surveillance.process_new_events()
        return result

    def cancel_all(self, participant_id: str) -> int:
        """Cancel all of a participant's resting orders."""
        n = self.engine.cancel_all(participant_id, self.clock_ms)
        self.surveillance.process_new_events()
        return n

    def cancel(self, participant_id: str, order_id: str) -> CancelResult:
        """Cancel an order for a human or agent."""
        result = self.engine.cancel_order(participant_id, order_id, self.clock_ms)
        self.surveillance.process_new_events()
        return result

    def reset_kill(self, participant_id: str) -> bool:
        """Admin: lift a participant's kill switch."""
        ok = self.engine.reset_kill(participant_id, self.clock_ms)
        self.surveillance.process_new_events()
        return ok

    def _apply(self, pid: str, action: PlaceOrder | CancelOrder) -> None:
        if isinstance(action, PlaceOrder):
            self.engine.submit_order(
                pid,
                action.side,
                action.type,
                action.qty,
                action.price_ticks,
                self.clock_ms,
                action.tag,
            )
        else:
            self.engine.cancel_order(pid, action.order_id, self.clock_ms)

    # ---- views ---------------------------------------------------------------------------------
    def _market_snapshot(self) -> MarketSnapshot:
        book = self.engine.book
        mid = self.engine.mid()
        return MarketSnapshot(
            ts_ms=self.clock_ms,
            tick=self.tick,
            last=self.engine.last_price,
            best_bid=book.best_bid(),
            best_ask=book.best_ask(),
            mid=float(mid) if mid is not None else None,
            bids=tuple(book.depth(Side.BUY, 5)),
            asks=tuple(book.depth(Side.SELL, 5)),
            regime=self.config.regime,
            volume=self.engine.total_volume,
        )

    def _account_snapshot(self, pid: str) -> AccountSnapshot:
        a = self.engine.accounts[pid]
        return AccountSnapshot(
            participant_id=pid,
            position=a.position,
            cash_cents=a.cash,
            position_limit=a.limits.position_limit,
            max_order_qty=a.limits.max_order_qty,
            open_orders=tuple(
                OpenOrder(o.order_id, o.side, o.price_ticks or 0, o.remaining_qty, o.ts_ms)
                for o in a.open_orders.values()
            ),
            killed=pid in self.engine.killed,
        )

    def visible_accounts(self) -> list[Account]:
        """Every participant except hidden system ones."""
        return [a for a in self.engine.accounts.values() if a.kind is not ParticipantKind.SYSTEM]

    def leaderboard(self) -> list[dict]:
        """Participants ranked by total P&L."""
        mark = self.engine.mark_price()
        alerts_by: dict[str, int] = {}
        for alert in self.surveillance.alerts:
            alerts_by[alert.participant_id] = alerts_by.get(alert.participant_id, 0) + 1
        rows = sorted(self.visible_accounts(), key=lambda a: a.total_pnl(mark), reverse=True)
        return [
            {
                "rank": i + 1,
                "participant_id": a.participant_id,
                "display_name": a.display_name,
                "kind": a.kind.value,
                "bot_type": a.meta.get("bot_type"),
                "role": a.meta.get("role"),
                "position": a.position,
                "realised_pnl": round(float(a.realised) / 100, 2),
                "unrealised_pnl": round(float(a.unrealised(mark)) / 100, 2),
                "total_pnl": round(float(a.total_pnl(mark)) / 100, 2),
                "fills": a.fills,
                "volume": a.volume,
                "orders": a.orders_submitted,
                "alerts": alerts_by.get(a.participant_id, 0),
                "kill_switched": a.participant_id in self.engine.killed,
            }
            for i, a in enumerate(rows)
        ]

    def _set_enforce(self, on: bool) -> None:
        self.surveillance.enforce = on
        if self.adaptive is not None:
            self.adaptive.enforce = on

    def regulators(self) -> list[str]:
        """Participant ids of the human regulators."""
        return [
            a.participant_id
            for a in self.engine.accounts.values()
            if a.meta.get("role") == "regulator"
        ]

    def alerts_hidden(self) -> bool:
        """In a regulator round, surveillance's alerts stay hidden until every regulator has
        flagged someone (or the round is over). Surveillance itself still runs as normal."""
        if not self.config.regulator_mode or self.status == "ended":
            return False
        regs = self.regulators()
        if not regs:
            return True
        return not all(any(f["by"] == r for f in self.flags) for r in regs)

    def _summaries(self) -> dict:
        from app.summary import summaries  # local: summary imports this module

        return summaries(self)

    def clock(self) -> dict:
        """Session clock and state for the UI."""
        return {
            "regulator_mode": self.config.regulator_mode,
            "surveillance_hidden": self.alerts_hidden(),
            "session_id": self.id,
            "name": self.config.name,
            "status": self.status,
            "clock_ms": self.clock_ms,
            "duration_ms": self.duration_ms,
            "remaining_ms": max(0, self.duration_ms - self.clock_ms),
            "regime": self.config.regime,
            "end_reason": self.end_reason,
        }

    def _sample_pnl(self, force: bool = False) -> None:
        if not force and self.clock_ms < self._next_pnl_sample:
            return
        self._next_pnl_sample = self.clock_ms + PNL_SAMPLE_MS
        mark = self.engine.mark_price()
        mid = self.engine.mid()
        accounts = self.visible_accounts()
        self.pnl_history.append(
            {
                "t": self.clock_ms / 1000,
                "pnl": {
                    a.participant_id: round(float(a.total_pnl(mark)) / 100, 2) for a in accounts
                },
                "pos": {a.participant_id: a.position for a in accounts},
                "mid": round(float(mid) / 100, 4) if mid is not None else None,
            }
        )

    def report(self) -> dict:
        """Results: leaderboard, P&L curves, surveillance report and activity stats."""
        return {
            "session": self.clock(),
            "config": self.config.to_dict(),
            "leaderboard": self.leaderboard(),
            "pnl_history": self.pnl_history,
            "surveillance": self.surveillance.report(),
            "agents": [a.describe() for a in self.agents],
            # The neutral names the bots traded under while the round was live (see api/mask.py).
            "summaries": self._summaries() if self.status == "ended" else {},
            "aliases": (
                dict(getattr(getattr(self, "_public_mask", None), "names", {}) or {})
                if self.status == "ended"
                else {}
            ),
            "market": {
                **self.engine.market_snapshot(5),
                "candles": len(self.market_data.candles),
            },
            "events": len(self.engine.log),
            "versions": self.versions,
        }
