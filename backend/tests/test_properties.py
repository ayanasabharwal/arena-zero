"""Property tests: random order streams keep every engine invariant (hypothesis)."""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.engine.matching import MatchingEngine, check_invariants
from app.engine.models import EngineConfig, OrderType, ParticipantKind, Side
from app.engine.replay import verify_replay

PIDS = ["A", "B", "C", "D"]

action = st.tuples(
    st.sampled_from(PIDS),
    st.sampled_from(["limit", "limit", "limit", "market", "cancel", "cancel_all"]),
    st.sampled_from([Side.BUY, Side.SELL]),
    st.integers(min_value=-3, max_value=600),  # qty, includes invalid values
    st.integers(min_value=-15, max_value=15),  # price offset in ticks from 100.00
    st.integers(min_value=0, max_value=50),  # which open order to cancel
)


def fresh_engine() -> MatchingEngine:
    eng = MatchingEngine(EngineConfig())
    for pid in PIDS:
        eng.add_participant(pid, pid, ParticipantKind.BOT, 0)
    eng.set_state("running", 0)
    return eng


def apply(eng: MatchingEngine, step: int, act: tuple) -> None:
    pid, kind, side, qty, offset, pick = act
    ts = step * 60  # 16 orders/s overall, under every per-participant rate limit
    if kind == "limit":
        eng.submit_order(pid, side, OrderType.LIMIT, qty, 10_000 + offset, ts)
    elif kind == "market":
        eng.submit_order(pid, side, OrderType.MARKET, qty, None, ts)
    elif kind == "cancel":
        open_ids = sorted(eng.accounts[pid].open_orders)
        target = open_ids[pick % len(open_ids)] if open_ids else "missing"
        eng.cancel_order(pid, target, ts)
    else:
        eng.cancel_all(pid, ts)


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(action, min_size=1, max_size=120))
def test_random_streams_keep_invariants(actions):
    eng = fresh_engine()
    for step, act in enumerate(actions):
        apply(eng, step, act)
        assert check_invariants(eng) == [], f"after step {step}: {act}"


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(action, min_size=1, max_size=120))
def test_random_streams_replay_exactly(actions):
    eng = fresh_engine()
    for step, act in enumerate(actions):
        apply(eng, step, act)
    check = verify_replay(eng.log.all(), eng.config)
    assert check.ok, check.detail
