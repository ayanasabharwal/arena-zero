"""Milestone 6: concurrency and race conditions.

Many clients at once against a running session (real clock, AI agent thinking outside the lock),
races at every cap (agents per session, sessions per server), and parallel writes to the files the
server keeps (league, memory, accounts, saved sessions). After each test the exchange invariants
must hold and the event log must replay exactly.
"""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import archive, arena
from app.accounts import AccountError, AccountStore
from app.agents.memory import MemoryStore
from app.api import gateway
from app.engine.matching import check_invariants
from app.engine.replay import verify_replay
from app.engine.session import AgentSpec, BotSpec, Session, SessionConfig
from app.main import app, manager

BODY = {
    "name": "Race test",
    "duration_s": 120,
    "seed": 9,
    "bots": [
        {"type": "liquidity", "count": 2},
        {"type": "noise", "count": 3},
        {"type": "momentum", "count": 1},
    ],
    "llm_agents": [{"type": "market_maker"}, {"type": "directional"}],
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    manager.sessions.clear()


def _create(client: TestClient) -> tuple[str, dict]:
    data = client.post("/sessions", json=BODY).json()
    return data["session_id"], {"Authorization": f"Bearer {data['admin_token']}"}


def test_many_clients_trading_at_once_keep_the_exchange_consistent(client):
    sid, admin = _create(client)
    managed = manager.get(sid)
    managed.session.llm_client.mock_delay_s = 0.03  # model "thinks" outside the lock
    traders = []
    for i in range(6):
        res = client.post(f"/sessions/{sid}/join", json={"display_name": f"T{i}"}).json()
        traders.append({"Authorization": f"Bearer {res['token']}"})
    assert client.post(f"/sessions/{sid}/start", headers=admin).status_code == 200

    def hammer(i: int) -> list[dict]:
        out = []
        for k in range(30):
            side = "BUY" if (i + k) % 2 else "SELL"
            body = {"side": side, "type": "LIMIT", "qty": 1 + k % 7, "price": 99.9 + (k % 5) / 50}
            if k % 6 == 5:
                body = {"side": side, "type": "MARKET", "qty": 3}
            r = client.post(f"/sessions/{sid}/orders", json=body, headers=traders[i])
            out.append(r.json() | {"_code": r.status_code})
            if k % 4 == 3 and out[-1].get("order_id"):
                client.delete(f"/sessions/{sid}/orders/{out[-1]['order_id']}", headers=traders[i])
        return out

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = [r for batch in pool.map(hammer, range(6)) for r in batch]
    assert len(results) == 180
    assert all(r["_code"] in (200, 429) for r in results)
    ids = [r["order_id"] for r in results if r.get("order_id")]
    assert len(ids) == len(set(ids))  # no order id handed out twice
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and not all(
        a.stats["decisions"] for a in managed.session.agents
    ):
        time.sleep(0.1)  # both AI agents get at least one turn in while trading continues
    client.post(f"/sessions/{sid}/end", headers=admin)
    s = managed.session
    assert check_invariants(s.engine) == []
    assert verify_replay(s.engine.log.all()).ok
    seqs = [e.seq for e in s.engine.log.all()]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
    for acc in s.engine.accounts.values():
        if acc.meta.get("hidden"):
            continue
        assert abs(acc.position) <= acc.limits.position_limit
    assert all(a.stats["decisions"] for a in s.agents)


def test_agent_turn_racing_the_clock_is_applied_safely():
    """An agent whose answer arrives after the market moved: orders apply at arrival time."""
    cfg = SessionConfig(
        duration_s=30,
        bots=[BotSpec("liquidity", 2), BotSpec("noise", 3)],
        llm_agents=[AgentSpec("market_maker"), AgentSpec("directional")],
        seed=12,
    )
    s = Session(cfg)
    s.llm_client.mock_delay_s = 0.02
    lock = asyncio.Lock()
    tasks: set = set()

    async def clock() -> None:
        s.start()
        while True:
            async with lock:
                alive = s.step()
                due = s.due_agents()
            for agent in due:
                agent.in_flight = True
                task = asyncio.ensure_future(turn(agent))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            if not alive:
                return
            await asyncio.sleep(0)

    async def turn(agent) -> None:
        from app.agents.runner import agent_turn

        agent.in_flight = False
        await agent_turn(s, agent, lock)

    async def main() -> None:
        await clock()
        await asyncio.sleep(0.2)  # let late answers land after the end

    asyncio.run(main())
    assert check_invariants(s.engine) == []
    assert verify_replay(s.engine.log.all()).ok
    late = [d for a in s.agents for d in a.history if d["skipped"]]
    assert all("session is" in d["error"] or d["error"] for d in late)


def test_agent_registration_cap_holds_under_a_race(client):
    sid, _ = _create(client)

    def register(i: int) -> int:
        return client.post(
            f"/v1/sessions/{sid}/agents", json={"display_name": f"bot{i}"}
        ).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(register, range(12)))
    assert codes.count(201) == gateway.MAX_AGENTS_PER_SESSION
    assert all(c in (201, 409, 429) for c in codes)


def test_session_cap_holds_under_a_race(client, monkeypatch):
    monkeypatch.setattr(manager.settings, "max_concurrent_sessions", 3)
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(lambda _: client.post("/sessions", json=BODY).status_code, range(8)))
    assert codes.count(201) == 3
    assert set(codes) <= {201, 429}


def test_same_username_registered_from_many_threads_once(tmp_path):
    store = AccountStore("s", tmp_path)
    wins, errors = [], []

    def go(i: int) -> None:
        try:
            wins.append(store.register("racer", f"password{i}"))
        except AccountError as exc:
            errors.append(exc.status)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1 and errors == [409] * 7


def test_parallel_memory_writes_lose_nothing(tmp_path):
    store = MemoryStore(tmp_path)

    def write(i: int) -> None:
        store.append("k", {"session_id": f"s{i}", "pnl": float(i)})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(25)))
    got = {e["session_id"] for e in store.load("k")["sessions"]}
    assert got == {f"s{i}" for i in range(25)}


def test_parallel_league_and_archive_writes(tmp_path):
    sessions = []
    for seed in range(4):
        cfg = SessionConfig(duration_s=20, bots=[BotSpec("liquidity", 2), BotSpec("noise", 2)])
        cfg.seed = seed + 1
        s = Session(cfg)
        s.join_human(f"P{seed}")
        s.run_to_end()
        sessions.append(s)
    league = tmp_path / "league.json"
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda s: arena.record(s, league), sessions * 2))  # each twice, at once
        list(pool.map(archive.save, sessions * 2))
    recorded = arena._load(league)["sessions"]
    assert set(recorded) == {s.id for s in sessions}
    assert {x["session_id"] for x in archive.index()} == {s.id for s in sessions}
