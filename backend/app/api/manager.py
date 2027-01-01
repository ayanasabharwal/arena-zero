"""Session manager: creates sessions, signs tokens, runs session clocks and enforces caps."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import random
import time
from dataclasses import dataclass, field

from app import archive, arena
from app.agents import LLMAgent
from app.agents.memory import MemoryStore
from app.agents.runner import agent_turn
from app.api.schemas import CreateSessionIn
from app.api.ws import WsHub
from app.config import Settings
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig, SessionError

ENDED_SESSIONS_KEPT = 20
JANITOR_EVERY_S = 30


class ManagerError(Exception):
    """A request the manager refuses; ``status`` is the HTTP status to return."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class ManagedSession:
    """A session plus the runtime pieces around it."""

    session: Session
    hub: WsHub
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    task: asyncio.Task | None = None
    last_activity: float = field(default_factory=time.monotonic)
    ended_at: float | None = None
    agent_tasks: set = field(default_factory=set)

    def touch(self) -> None:
        """Record activity (for the idle timeout)."""
        self.last_activity = time.monotonic()


class TokenSigner:
    """Tiny HMAC token: ``base64(session_id|subject|role).signature``. No expiry in v1."""

    def __init__(self, secret: str) -> None:
        self._key = secret.encode()

    def sign(self, session_id: str, subject: str, role: str) -> str:
        """Create a token for ``subject`` (a participant id or ``admin``)."""
        body = base64.urlsafe_b64encode(f"{session_id}|{subject}|{role}".encode()).decode()
        return f"{body}.{self._mac(body)}"

    def verify(self, token: str, session_id: str) -> tuple[str, str] | None:
        """Return ``(subject, role)`` if the token is valid for this session."""
        try:
            body, mac = token.rsplit(".", 1)
            if not hmac.compare_digest(mac, self._mac(body)):
                return None
            sid, subject, role = base64.urlsafe_b64decode(body.encode()).decode().split("|")
        except ValueError:
            return None
        return (subject, role) if sid == session_id else None

    def _mac(self, body: str) -> str:
        digest = hmac.new(self._key, body.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode().rstrip("=")


class SessionManager:
    """Owns every live session in this process (one Uvicorn worker; see ARCHITECTURE.md)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.signer = TokenSigner(settings.session_token_secret)
        self.memory_store = MemoryStore()
        self.sessions: dict[str, ManagedSession] = {}
        self._janitor: asyncio.Task | None = None

    # ---- lifecycle of the manager --------------------------------------------------------------
    def start_background(self) -> None:
        """Start the idle-session janitor (call from the app lifespan)."""
        if self._janitor is None:
            self._janitor = asyncio.create_task(self._janitor_loop())

    async def shutdown(self) -> None:
        """Stop every clock and the janitor."""
        tasks = [m.task for m in self.sessions.values() if m.task]
        tasks += [t for m in self.sessions.values() for t in m.agent_tasks]
        tasks += [self._janitor] if self._janitor else []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._janitor = None

    # ---- session CRUD --------------------------------------------------------------------------
    def active_count(self) -> int:
        """Sessions that are not ended."""
        return sum(1 for m in self.sessions.values() if m.session.status != "ended")

    def create(self, body: CreateSessionIn) -> tuple[ManagedSession, str]:
        """Create a session. Returns it and its admin token."""
        if self.active_count() >= self.settings.max_concurrent_sessions:
            raise ManagerError(
                429,
                f"Too many sessions running (max {self.settings.max_concurrent_sessions}). "
                "End one or try again later.",
            )
        if body.duration_s > self.settings.max_session_duration_s:
            raise ManagerError(
                422, f"duration_s may not exceed {self.settings.max_session_duration_s}"
            )
        config = SessionConfig(
            name=body.name,
            duration_s=body.duration_s,
            start_price=body.start_price,
            regime=body.regime,
            bots=[BotSpec(b.type, b.count, b.params or {}) for b in body.bots],
            seed=body.seed if body.seed is not None else random.randint(1, 1_000_000),
            tick_ms=self.settings.tick_ms,
            llm_agents=[
                AgentSpec(a.type, a.model_tier, a.objective, a.memory, strategy=a.strategy)
                for a in body.llm_agents
            ],
            surveillance=body.surveillance,
            scenario=body.scenario,
            challenges=list(body.challenges),
            regulator_mode=body.regulator_mode,
        )
        try:
            session = Session(
                config, agent_config=self.settings.agent_config(), memory_store=self.memory_store
            )
        except SessionError as exc:
            raise ManagerError(422, str(exc)) from exc
        session.on_end.append(arena.record)  # league entry for sessions with human players
        session.on_end.append(archive.save)  # saved to disk so results survive a restart
        managed = ManagedSession(session, WsHub(session))
        self.sessions[session.id] = managed
        self._trim_ended()
        return managed, self.signer.sign(session.id, "admin", "admin")

    def get(self, session_id: str) -> ManagedSession:
        """Look up a session or raise 404."""
        managed = self.sessions.get(session_id)
        if managed is None:
            raise ManagerError(404, "Session not found. It may have expired.")
        return managed

    def require_admin(self, managed: ManagedSession, token: str | None) -> None:
        """Raise 403 unless ``token`` is this session's admin token."""
        claims = self.signer.verify(token or "", managed.session.id)
        if claims is None or claims[1] != "admin":
            raise ManagerError(403, "Admin token required for this action.")

    def participant_for(self, managed: ManagedSession, token: str | None) -> str:
        """Return the participant id for a valid participant token, or raise 401."""
        claims = self.signer.verify(token or "", managed.session.id)
        if (
            claims is None
            or claims[1] != "participant"
            or claims[0] not in managed.session.engine.accounts
        ):
            raise ManagerError(401, "Join the session first (missing or invalid token).")
        return claims[0]

    def join_token(self, managed: ManagedSession, participant_id: str) -> str:
        """Sign a participant token."""
        return self.signer.sign(managed.session.id, participant_id, "participant")

    # ---- clock ---------------------------------------------------------------------------------
    async def start(self, managed: ManagedSession) -> None:
        """Start or resume the session and its clock task."""
        async with managed.lock:
            managed.session.start()
        managed.touch()
        if managed.task is None or managed.task.done():
            managed.task = asyncio.create_task(self._run(managed))
        await managed.hub.flush()

    async def pause(self, managed: ManagedSession) -> None:
        """Pause the session (the clock task stays alive but idle)."""
        async with managed.lock:
            managed.session.pause()
        managed.touch()
        await managed.hub.flush()

    async def end(self, managed: ManagedSession, reason: str = "ended by admin") -> None:
        """End the session and stop its clock."""
        async with managed.lock:
            managed.session.end(reason)
        managed.ended_at = time.monotonic()
        await managed.hub.flush()

    async def _run(self, managed: ManagedSession) -> None:
        tick_s = managed.session.config.tick_ms / 1000
        loop = asyncio.get_running_loop()
        next_at = loop.time()
        while managed.session.status != "ended":
            next_at += tick_s
            async with managed.lock:
                if managed.session.status == "running":
                    managed.session.step()
                    if managed.session.status == "ended":
                        managed.ended_at = time.monotonic()
                due = managed.session.due_agents()
            for agent in due:
                agent.in_flight = True
                managed.agent_tasks.add(asyncio.create_task(self._agent_turn(managed, agent)))
            await managed.hub.flush()
            delay = next_at - loop.time()
            if delay < -1.0:  # fell far behind (e.g. laptop asleep): don't try to catch up
                next_at = loop.time()
                delay = 0
            await asyncio.sleep(max(0.0, delay))

    async def _agent_turn(self, managed: ManagedSession, agent: LLMAgent) -> None:
        """Run one LLM decision without holding the lock during the model call."""
        try:
            await agent_turn(managed.session, agent, managed.lock)
            await managed.hub.flush()
        finally:
            managed.agent_tasks.discard(asyncio.current_task())

    # ---- housekeeping --------------------------------------------------------------------------
    async def _janitor_loop(self) -> None:
        while True:
            await asyncio.sleep(JANITOR_EVERY_S)
            await self.reap_idle()

    async def reap_idle(self) -> None:
        """End sessions that are not running and have been idle past the timeout."""
        limit = self.settings.idle_session_timeout_s
        now = time.monotonic()
        for managed in list(self.sessions.values()):
            s = managed.session
            if s.status in ("created", "paused") and now - managed.last_activity > limit:
                await self.end(managed, f"auto-ended after {limit // 60} minutes idle")
        self._trim_ended()

    def _trim_ended(self) -> None:
        ended = sorted(
            (m for m in self.sessions.values() if m.session.status == "ended"),
            key=lambda m: m.ended_at or 0,
        )
        for managed in ended[:-ENDED_SESSIONS_KEPT]:
            self.sessions.pop(managed.session.id, None)
