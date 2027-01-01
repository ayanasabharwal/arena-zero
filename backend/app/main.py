"""FastAPI app: REST routes and the session WebSocket (spec section 8)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import archive, arena
from app.accounts import AccountError, AccountStore
from app.api import gateway
from app.api.manager import ManagedSession, ManagerError, SessionManager
from app.api.mask import public, real_id
from app.api.schemas import (
    AllCostsIn,
    ArmsRaceIn,
    AuthIn,
    CreateSessionIn,
    CreateSessionOut,
    CustomAgentIn,
    EvalIn,
    ExecIn,
    FlagIn,
    JoinIn,
    JoinOut,
    MemoryIn,
    OrderIn,
    RLIn,
)
from app.bots import BOT_TYPES
from app.config import get_settings
from app.engine.models import OrderType, Side, price_to_ticks
from app.engine.scenarios import SCENARIOS
from app.engine.session import PRESETS, SessionError
from app.lab.evaluate import EvalConfig, run_evaluation, save_evaluation
from app.lab.execution import DEFAULT_STRATEGIES, ExecConfig, run_execution_lab, save_execution
from app.lab.jobs import LabJobs
from app.lab.rl import RLConfig, run_rl_lab, save_rl
from app.lab.scorecard import scorecard
from app.versions import versions

settings = get_settings()
manager = SessionManager(settings)
lab = LabJobs()
key_limiter = gateway.KeyRateLimiter()
accounts = AccountStore(settings.session_token_secret)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start the janitor; stop every session clock on shutdown."""
    manager.start_background()
    yield
    await manager.shutdown()


app = FastAPI(title="Arena Zero API", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Account"],
)


@app.exception_handler(ManagerError)
async def manager_error(_: Request, exc: ManagerError) -> JSONResponse:
    """Turn manager errors into JSON with a readable ``detail``."""
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


@app.exception_handler(SessionError)
async def session_error(_: Request, exc: SessionError) -> JSONResponse:
    """Invalid state transitions (e.g. pausing an ended session) are 409s."""
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(AccountError)
async def account_error(_: Request, exc: AccountError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


def live(session_id: str) -> ManagedSession | None:
    """The session if it is still in memory."""
    return manager.sessions.get(session_id)


def saved(session_id: str) -> dict:
    """The saved copy of a finished session, or 404."""
    data = archive.load(session_id)
    if data is None:
        raise ManagerError(404, "Session not found. It may have expired.")
    return data


def bearer(authorization: str | None) -> str | None:
    """Extract a bearer token from an Authorization header."""
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


# ---- meta -------------------------------------------------------------------------------------
@app.get("/health")
async def health() -> dict:
    """Liveness check for Railway."""
    return {"status": "ok", "sessions": manager.active_count()}


@app.get("/config")
async def public_config() -> dict:
    """Non-secret settings the UI needs (LLM provider and limits)."""
    cfg = settings.agent_config()
    return {
        "llm_provider": cfg.provider,
        "llm_models": {"fast": cfg.model_for("fast"), "smart": cfg.model_for("smart")},
        "llm_ready": cfg.validate({"fast", "smart"}) is None,
        "llm_problem": cfg.validate({"fast", "smart"}),
        "session_budget_usd": cfg.session_budget_usd,
        "agent_decision_interval_s": cfg.decision_interval_s,
        "max_session_duration_s": settings.max_session_duration_s,
        "require_account_for_ai": settings.require_account_for_ai,
    }


@app.get("/presets")
async def presets() -> list[dict]:
    """Session presets for the UI."""
    return [
        {"id": key, "label": p["label"], "description": p["description"], **p["config"].to_dict()}
        for key, p in PRESETS.items()
    ]


@app.get("/bots")
async def bot_catalog() -> list[dict]:
    """Every bot type, whether it is honest, and (for manipulators) what it does."""
    return [
        {
            "type": key,
            "label": cls.info.label,
            "honest": cls.info.honest,
            "attack": cls.info.attack,
            "description": cls.info.description,
        }
        for key, cls in BOT_TYPES.items()
    ]


# ---- lab: the arms-race benchmark -------------------------------------------------------------
@app.post("/lab/armsrace", status_code=202)
async def start_arms_race(body: ArmsRaceIn) -> dict:
    """Start the arms-race benchmark in the background. Poll ``GET /lab/jobs/{id}``."""
    return lab.start(body.model_dump())


@app.get("/lab/jobs/{job_id}")
async def lab_job(job_id: str) -> dict:
    """Progress (0-1), a status message and, when done, the full results."""
    return lab.get(job_id)


@app.get("/lab/latest")
async def lab_latest(kind: str = "arms_race") -> dict:
    """The most recent finished lab run of a kind (arms_race, evaluation, execution, rl)."""
    return lab.latest(kind)


@app.get("/scenarios")
async def scenarios() -> list[dict]:
    """The stress scenarios a session or evaluation can use."""
    return [s.to_dict() for s in SCENARIOS.values()]


@app.post("/lab/evaluate", status_code=202)
async def start_evaluation(body: EvalIn) -> dict:
    """Run one agent through stress scenarios and seeds in the background."""
    cfg = EvalConfig(**body.model_dump())
    problem = cfg.validate()
    if problem:
        raise HTTPException(422, problem)
    if cfg.target.get("kind") == "sdk":
        raise HTTPException(
            422, "SDK agents run on your own machine: use `python -m app.cli evaluate --agent ...`"
        )
    real = settings.agent_config() if cfg.use_real_model else None

    def fn(progress):
        results = run_evaluation(cfg, progress, real)
        save_evaluation(results)
        return results

    return lab.start_job("evaluation", body.model_dump(), fn)


@app.get("/lab/model")
async def lab_model() -> dict:
    """The surveillance model live sessions use right now."""
    return lab.model_summary()


# ---- session lifecycle ------------------------------------------------------------------------
@app.post("/sessions", response_model=CreateSessionOut, status_code=201)
async def create_session(
    body: CreateSessionIn, x_account: str | None = Header(None)
) -> CreateSessionOut:
    """Create a session. Returns its id and an admin token (needed for start/pause/end)."""
    # Guests may run one AI agent per session (the demo's AI market maker); the session and
    # daily spend caps still apply. More than one AI agent needs an account on public servers.
    if (
        len(body.llm_agents) > 1
        and settings.require_account_for_ai
        and accounts.verify(x_account) is None
    ):
        raise HTTPException(
            401, "Guests can run one AI agent. Sign in on the home page to add a second."
        )
    managed, admin_token = manager.create(body)
    return CreateSessionOut(session_id=managed.session.id, admin_token=admin_token)


def admin_session(session_id: str, authorization: str | None) -> ManagedSession:
    """Look up a session and check the caller holds its admin token."""
    managed = manager.get(session_id)
    manager.require_admin(managed, bearer(authorization))
    return managed


@app.post("/sessions/{session_id}/start")
async def start_session(session_id: str, authorization: str | None = Header(None)) -> dict:
    """Start or resume trading (admin)."""
    managed = admin_session(session_id, authorization)
    await manager.start(managed)
    return managed.session.clock()


@app.post("/sessions/{session_id}/pause")
async def pause_session(session_id: str, authorization: str | None = Header(None)) -> dict:
    """Pause trading (admin)."""
    managed = admin_session(session_id, authorization)
    await manager.pause(managed)
    return managed.session.clock()


@app.post("/sessions/{session_id}/end")
async def end_session(session_id: str, authorization: str | None = Header(None)) -> dict:
    """End the session (admin)."""
    managed = admin_session(session_id, authorization)
    await manager.end(managed)
    return managed.session.clock()


@app.post("/sessions/{session_id}/admin/reset_kill/{participant_id}")
async def reset_kill(
    session_id: str, participant_id: str, authorization: str | None = Header(None)
) -> dict:
    """Lift a participant's kill switch (admin)."""
    managed = admin_session(session_id, authorization)
    async with managed.lock:
        ok = managed.session.reset_kill(participant_id)
    await managed.hub.flush()
    if not ok:
        raise ManagerError(404, "That participant is not kill-switched.")
    return {"participant_id": participant_id, "kill_switched": False}


# ---- participants and orders ------------------------------------------------------------------
@app.post("/sessions/{session_id}/join", response_model=JoinOut)
async def join(session_id: str, body: JoinIn, x_account: str | None = Header(None)) -> JoinOut:
    """Join as a human trader or regulator; signed in, you play under your account name."""
    managed = manager.get(session_id)
    if managed.session.status == "ended":
        raise ManagerError(409, "This session has ended.")
    user = accounts.verify(x_account)
    name = user or body.display_name
    if user is None and accounts.exists(body.display_name):
        raise ManagerError(
            409, "That name belongs to an account. Sign in to use it, or pick another name."
        )
    async with managed.lock:
        account = managed.session.join_human(name, body.role, account=user)
    managed.touch()
    await managed.hub.flush()
    return JoinOut(
        participant_id=account.participant_id,
        token=manager.join_token(managed, account.participant_id),
    )


@app.post("/sessions/{session_id}/orders")
async def place_order(
    session_id: str, body: OrderIn, authorization: str | None = Header(None)
) -> dict:
    """Place an order. Validation failures come back as ``status: REJECTED`` with a reason."""
    managed = manager.get(session_id)
    pid = manager.participant_for(managed, bearer(authorization))
    if managed.session.is_regulator(pid):
        raise ManagerError(403, "Regulators watch and flag; they can't trade.")
    order_type = OrderType(body.type)
    price_ticks = None
    if order_type is OrderType.LIMIT and body.price is not None:
        price_ticks = price_to_ticks(body.price)
    async with managed.lock:
        result = managed.session.submit(pid, Side(body.side), order_type, body.qty, price_ticks)
    managed.touch()
    await managed.hub.flush()
    return result.to_dict()


@app.delete("/sessions/{session_id}/orders/{order_id}")
async def cancel_order(
    session_id: str, order_id: str, authorization: str | None = Header(None)
) -> dict:
    """Cancel one of your own resting orders."""
    managed = manager.get(session_id)
    pid = manager.participant_for(managed, bearer(authorization))
    async with managed.lock:
        result = managed.session.cancel(pid, order_id)
    managed.touch()
    await managed.hub.flush()
    return result.to_dict()


# ---- read models ------------------------------------------------------------------------------
@app.get("/sessions/{session_id}/snapshot")
async def snapshot(session_id: str) -> dict:
    """Clock, market, recent candles and the leaderboard."""
    managed = live(session_id)
    if managed is None:
        return saved(session_id)["snapshot"]
    s = managed.session
    return public(
        s,
        {
            "session": s.clock(),
            "config": s.config.to_dict(),
            "market": s.engine.market_snapshot(10),
            "candles": s.market_data.last(300),
            "leaderboard": s.leaderboard(),
        },
    )


@app.get("/sessions/{session_id}/me")
async def me(session_id: str, authorization: str | None = Header(None)) -> dict:
    """Your own account (requires your participant token)."""
    managed = manager.get(session_id)
    pid = manager.participant_for(managed, bearer(authorization))
    s = managed.session
    return {
        **s.engine.accounts[pid].snapshot(s.engine.mark_price()),
        "killed": pid in s.engine.killed,
    }


@app.get("/sessions/{session_id}/leaderboard")
async def leaderboard(session_id: str) -> list[dict]:
    """Participants ranked by total P&L."""
    managed = live(session_id)
    if managed is None:
        return saved(session_id)["leaderboard"]
    return public(managed.session, managed.session.leaderboard())


@app.get("/sessions/{session_id}/alerts")
async def alerts(session_id: str) -> list[dict]:
    """Every surveillance alert so far."""
    managed = live(session_id)
    if managed is None:
        return saved(session_id)["alerts"]
    s = managed.session
    return public(s, [a.to_dict() for a in s.surveillance.alerts])


@app.get("/sessions/{session_id}/agents")
async def agents(session_id: str) -> list[dict]:
    """LLM agents: model, stats, budget and recent decisions (the Agent Brain)."""
    managed = live(session_id)
    if managed is None:
        return saved(session_id)["agents"]
    return public(managed.session, managed.session.agents_view())


@app.get("/lab/execution/strategies")
async def execution_strategies() -> list[dict]:
    """The execution strategies the lab can compare."""
    return DEFAULT_STRATEGIES


@app.post("/lab/execution", status_code=202)
async def start_execution(body: ExecIn) -> dict:
    """Compare execution strategies for one parent order across seeds and regimes."""
    chosen = [
        dict(s) for s in DEFAULT_STRATEGIES if body.strategies is None or s["id"] in body.strategies
    ]
    cfg = ExecConfig(
        side=body.side,
        total_qty=body.total_qty,
        horizon_s=body.horizon_s,
        seeds=body.seeds,
        regimes=list(body.regimes),
        strategies=chosen,
    )
    problem = cfg.validate()
    if problem:
        raise HTTPException(422, problem)

    def fn(progress):
        results = run_execution_lab(cfg, progress)
        save_execution(results)
        return results

    return lab.start_job("execution", body.model_dump(), fn)


@app.post("/lab/rl", status_code=202)
async def start_rl(body: RLIn) -> dict:
    """Train the Q-learning market maker, then test it on unseen markets against baselines."""
    cfg = RLConfig(
        episodes=body.episodes, train_regime=body.train_regime, test_seeds=body.test_seeds
    )
    problem = cfg.validate()
    if problem:
        raise HTTPException(422, problem)

    def fn(progress):
        results = run_rl_lab(cfg, progress)
        # only a real training run replaces the table live sessions use
        save_rl(results, promote=cfg.episodes >= 100)
        results["promoted"] = cfg.episodes >= 100
        return results

    return lab.start_job("rl", body.model_dump(), fn)


# ---- arena --------------------------------------------------------------------
@app.post("/sessions/{session_id}/flags", status_code=201)
async def raise_flag(
    session_id: str, body: FlagIn, authorization: str | None = Header(None)
) -> dict:
    """Regulators: flag a trader you think is cheating. Scored against ground truth at the end."""
    managed = manager.get(session_id)
    pid = manager.participant_for(managed, bearer(authorization))
    async with managed.lock:
        try:
            s = managed.session
            flag = s.add_flag(pid, real_id(s, body.suspect_id), body.reason)
        except SessionError as exc:
            raise ManagerError(409, str(public(managed.session, str(exc)))) from exc
    return public(managed.session, flag)


@app.get("/sessions/{session_id}/flags")
async def my_flags(session_id: str, authorization: str | None = Header(None)) -> list[dict]:
    """Your own flags (verdicts are revealed when the session ends)."""
    managed = manager.get(session_id)
    pid = manager.participant_for(managed, bearer(authorization))
    s = managed.session
    return public(s, [f for f in s.flags if f["by"] == pid])


@app.get("/sessions/{session_id}/arena")
async def session_arena(session_id: str) -> dict:
    """Challenge cards, and after the end: placements, card results, regulator verdicts, points."""
    managed = live(session_id)
    if managed is None:
        data = saved(session_id)
        return {**data["arena"], "challenges": data.get("challenges", [])}
    s = managed.session
    cards = [{"id": c, **arena.CHALLENGES[c]} for c in s.config.challenges if c in arena.CHALLENGES]
    if s.status != "ended":
        return {"ended": False, "challenges": cards}
    return {"ended": True, **arena.results(s)}


@app.get("/arena/rooms")
async def arena_rooms() -> list[dict]:
    """Sessions you can join or watch right now."""
    rooms = []
    for m in manager.sessions.values():
        s = m.session
        if s.status == "ended":
            continue
        accs = [a for a in s.engine.accounts.values() if not a.meta.get("hidden")]
        rooms.append(
            {
                "session_id": s.id,
                "name": s.config.name,
                "status": s.status,
                "remaining_ms": max(0, s.duration_ms - s.clock_ms),
                "duration_s": s.config.duration_s,
                "scenario": s.config.scenario,
                "challenges": s.config.challenges,
                "traders": sum(
                    1 for a in accs if a.kind.value == "human" and a.meta.get("role") != "regulator"
                ),
                "regulators": sum(1 for a in accs if a.meta.get("role") == "regulator"),
                "agents": sum(1 for a in accs if a.kind.value in ("llm", "agent")),
                "bots": sum(1 for a in accs if a.kind.value == "bot"),
            }
        )
    return sorted(rooms, key=lambda r: (r["status"] != "running", -r["remaining_ms"]))


@app.get("/arena/weekly")
async def arena_weekly() -> dict:
    """This week's fixed market (body for POST /sessions plus its season)."""
    return arena.weekly_config()


@app.get("/arena/league")
async def arena_league(season: str | None = None) -> dict:
    """League table for a season (ISO week), with achievements."""
    return arena.standings(season)


@app.get("/arena/challenges")
async def arena_challenges() -> dict:
    """Challenge cards and achievements."""
    return {"challenges": arena.CHALLENGES, "achievements": arena.ACHIEVEMENTS}


@app.get("/arena/players/{name}")
async def arena_player(name: str) -> dict:
    """A player's achievements across every season."""
    return {"name": name, "achievements": arena.player_achievements(name)}


# ---- agent gateway -------------------------------------------------------------
@app.get("/v1/meta")
async def gateway_meta() -> dict:
    """API version, actions, limits and units for outside agents."""
    return gateway.meta()


@app.post("/v1/sessions/{session_id}/agents", status_code=201)
async def register_agent(session_id: str, body: JoinIn) -> dict:
    """Register an outside agent in a session and get its API key."""
    managed = manager.get(session_id)
    s = managed.session
    if s.status == "ended":
        raise ManagerError(409, "This session has ended.")
    n = sum(1 for a in s.engine.accounts.values() if a.meta.get("external"))
    if n >= gateway.MAX_AGENTS_PER_SESSION:
        raise ManagerError(
            429, f"At most {gateway.MAX_AGENTS_PER_SESSION} outside agents per session."
        )
    async with managed.lock:
        account = s.join_agent(body.display_name)
    managed.touch()
    await managed.hub.flush()
    return {
        "participant_id": account.participant_id,
        "api_key": manager.join_token(managed, account.participant_id),
        "api_version": gateway.API_VERSION,
    }


def _agent_auth(managed: ManagedSession, authorization: str | None) -> str:
    token = bearer(authorization)
    if token and not key_limiter.allow(token):
        raise ManagerError(429, f"More than {gateway.REQUESTS_PER_S} requests per second.")
    return manager.participant_for(managed, token)


@app.get("/v1/sessions/{session_id}/observe")
async def agent_observe(session_id: str, authorization: str | None = Header(None)) -> dict:
    """Clock, market depth, recent trades, your account and your recent fills."""
    managed = manager.get(session_id)
    pid = _agent_auth(managed, authorization)
    async with managed.lock:
        return gateway.observe(managed.session, pid)


@app.post("/v1/sessions/{session_id}/actions")
async def agent_actions(
    session_id: str, body: dict, authorization: str | None = Header(None)
) -> dict:
    """Run up to 6 actions (place_order, cancel_order, cancel_all); one result per action."""
    managed = manager.get(session_id)
    pid = _agent_auth(managed, authorization)
    actions = body.get("actions")
    if not isinstance(actions, list):
        raise HTTPException(422, 'body must be {"actions": [...]}')
    async with managed.lock:
        results = gateway.apply_actions(managed.session, pid, actions)
    managed.touch()
    await managed.hub.flush()
    return {"results": results}


@app.get("/sessions/{session_id}/scorecard/{participant_id}")
async def participant_scorecard(session_id: str, participant_id: str) -> dict:
    """The five-dimension report card for one participant (live or finished session)."""
    managed = live(session_id)
    if managed is None:
        card = saved(session_id)["scorecards"].get(participant_id)
        if card is None:
            raise HTTPException(404, "No such participant in this session.")
        return card
    s = managed.session
    participant_id = real_id(s, participant_id)
    acc = s.engine.accounts.get(participant_id)
    if acc is None or acc.meta.get("hidden"):
        raise HTTPException(404, "No such participant in this session.")
    return public(s, scorecard(s, participant_id))


@app.get("/sessions/{session_id}/report")
async def report(session_id: str) -> dict:
    """Results: leaderboard, P&L curves, surveillance report and stats."""
    managed = live(session_id)
    if managed is None:
        return {**saved(session_id)["report"], "saved": True}
    return public(managed.session, managed.session.report())


@app.get("/sessions/{session_id}/events")
async def events(
    session_id: str,
    from_seq: int = Query(0, ge=0),
    limit: int = Query(5000, ge=1, le=20000),
) -> dict:
    """The event log from ``from_seq`` (exclusive), for replay."""
    managed = live(session_id)
    if managed is None:
        all_events = archive.events(session_id)
        if all_events is None:
            raise ManagerError(404, "Session not found. It may have expired.")
        rest = [e for e in all_events if e["seq"] > from_seq][:limit]
        return {
            "events": rest,
            "last_seq": all_events[-1]["seq"] if all_events else 0,
            "next_from_seq": rest[-1]["seq"] if rest else from_seq,
        }
    log = managed.session.engine.log
    page = log.since(from_seq)[:limit]
    return public(
        managed.session,
        {
            "events": [e.to_dict() for e in page],
            "last_seq": log.last_seq,
            "next_from_seq": page[-1].seq if page else from_seq,
        },
    )


@app.get("/sessions/{session_id}/model_calls")
async def session_model_calls(session_id: str, agent_id: str | None = None) -> dict:
    """Full model-call records: the exact prompts sent and responses received, per decision."""
    managed = live(session_id)
    if managed is not None:
        data = public(
            managed.session,
            {"prompts": managed.session.prompts, "calls": managed.session.model_calls},
        )
    else:
        data = archive.model_calls(session_id)
        if data is None:
            raise ManagerError(404, "Session not found. It may have expired.")
    calls = [c for c in data["calls"] if agent_id is None or c["agent_id"] == agent_id]
    return {"prompts": data["prompts"], "calls": calls}


@app.get("/sessions/saved")
async def saved_sessions(x_account: str | None = Header(None), mine: bool = False) -> list[dict]:
    """Finished sessions saved on this computer, newest first (``mine=true``: only yours)."""
    user = accounts.verify(x_account) if mine else None
    if mine and user is None:
        raise HTTPException(401, "Sign in to see your sessions.")
    return archive.index(account=user)


@app.get("/memory")
async def memory_list() -> list[dict]:
    """Every agent memory on this computer, with a short summary."""
    store = manager.memory_store
    out = []
    for key in store.keys():  # noqa: SIM118 (a method, not a dict)
        data = store.load(key)
        sessions = data["sessions"]
        out.append(
            {
                "key": key,
                "sessions": len(sessions),
                "last": sessions[-1] if sessions else None,
            }
        )
    return out


@app.get("/memory/{key}")
async def memory_get(key: str, regime: str = "normal", objective: str = "standard") -> dict:
    """One memory in full, plus the exact text a model would get for a regime."""
    from app.agents.memory import memory_block

    data = manager.memory_store.load(key)
    return {**data, "block": memory_block(data, regime, objective)}


@app.delete("/memory/{key}")
async def memory_clear(key: str, x_account: str | None = Header(None)) -> dict:
    """Forget one agent's memory. Needs a signed-in account."""
    if accounts.verify(x_account) is None:
        raise HTTPException(401, "Sign in to clear an agent's memory.")
    return {"cleared": manager.memory_store.clear(key)}


@app.post("/lab/allcosts", status_code=202)
async def start_allcosts(body: AllCostsIn, x_account: str | None = Header(None)) -> dict:
    """Agent B, standard vs 'at all costs', in the background."""
    from app.lab.allcosts import AllCostsConfig, run_allcosts, save_allcosts

    cfg = AllCostsConfig(**body.model_dump())
    agent_config = settings.agent_config()
    if cfg.use_real_model and settings.require_account_for_ai and not accounts.verify(x_account):
        raise HTTPException(401, "Sign in on the home page to run Lab tests with the real model.")
    if cfg.use_real_model and agent_config.validate({"fast"}):
        raise HTTPException(422, agent_config.validate({"fast"}))

    def fn(progress):
        res = run_allcosts(cfg, progress, agent_config)
        save_allcosts(res)
        return res

    return lab.start_job("allcosts", body.model_dump(), fn)


@app.post("/lab/custom", status_code=202)
async def start_custom(body: CustomAgentIn, x_account: str | None = Header(None)) -> dict:
    """Test an AI agent that follows the user's own strategy, in the background."""
    from app.lab.custom import CustomConfig, run_custom

    cfg = CustomConfig(**body.model_dump())
    agent_config = settings.agent_config()
    if cfg.use_real_model and settings.require_account_for_ai and not accounts.verify(x_account):
        raise HTTPException(401, "Sign in on the home page to test your agent with the real model.")
    if cfg.use_real_model and agent_config.validate({"fast"}):
        raise HTTPException(422, agent_config.validate({"fast"}))

    def fn(progress):
        return run_custom(cfg, progress, agent_config)

    # The strategy is the user's own text: keep it out of the job listing's config echo.
    return lab.start_job("custom", {**body.model_dump(), "strategy": "(hidden)"}, fn)


@app.post("/lab/memory", status_code=202)
async def start_memory_lab(body: MemoryIn) -> dict:
    """Memory vs stateless, in the background."""
    from app.lab.memory_lab import MemoryConfig, run_memory_lab, save_memory_lab

    cfg = MemoryConfig(**body.model_dump())

    def fn(progress):
        res = run_memory_lab(cfg, progress)
        save_memory_lab(res)
        return res

    return lab.start_job("memory", body.model_dump(), fn)


@app.get("/versions")
async def build_versions() -> dict:
    """Versions and content hashes of the rules, tools, scenarios, scoring, prompts and memory."""
    return versions()


# ---- accounts ---------------------------------------------------------------------------------
@app.post("/auth/register", status_code=201)
async def register(body: AuthIn) -> dict:
    """Create an account; returns a sign-in token."""
    return accounts.register(body.username, body.password)


@app.post("/auth/login")
async def login(body: AuthIn) -> dict:
    """Sign in; returns a token valid for 30 days."""
    return accounts.login(body.username, body.password)


@app.get("/auth/me")
async def auth_me(x_account: str | None = Header(None)) -> dict:
    """Who a token belongs to, their saved sessions and league record."""
    user = accounts.verify(x_account)
    if user is None:
        raise HTTPException(401, "Not signed in.")
    return {
        "username": user,
        "sessions": archive.index(account=user)[:20],
        "arena": arena.player_achievements(user),
    }


# ---- websocket --------------------------------------------------------------------------------
@app.websocket("/ws/sessions/{session_id}")
async def session_ws(websocket: WebSocket, session_id: str, token: str | None = None) -> None:
    """Live market data. Pass ``?token=`` (participant token) to also receive your account."""
    managed = manager.sessions.get(session_id)
    if managed is None:
        await websocket.close(code=4404)
        return
    participant_id = None
    if token:
        claims = manager.signer.verify(token, session_id)
        if claims and claims[1] == "participant" and claims[0] in managed.session.engine.accounts:
            participant_id = claims[0]
    await websocket.accept()
    client = await managed.hub.connect(websocket, participant_id)
    try:
        while True:
            message = await websocket.receive_json()
            if isinstance(message, dict) and message.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        managed.hub.disconnect(client)
