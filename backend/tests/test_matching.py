"""Unit tests: order book, matching, validation and cancels (spec section 4 and 11)."""

from __future__ import annotations

from app.engine.events import EventType
from app.engine.matching import MatchingEngine, check_invariants
from app.engine.models import (
    EngineConfig,
    OrderStatus,
    OrderType,
    ParticipantKind,
    RejectReason,
    Side,
    price_to_ticks,
)


def events_of(engine: MatchingEngine, type_: EventType) -> list[dict]:
    return [e.payload for e in engine.log.all() if e.type is type_]


def test_price_time_priority(desk, engine):
    first = desk.limit("A", "SELL", 100.00, 5)
    second = desk.limit("B", "SELL", 100.00, 5)
    better = desk.limit("C", "SELL", 99.99, 3)
    res = desk.limit("C", "BUY", 100.00, 6)  # C's own 99.99 ask is cancelled by STP first
    assert [t.seller_id for t in res.trades] == ["A", "B"]
    assert [t.qty for t in res.trades] == [5, 1]
    assert engine.get_order(better.order_id).status is OrderStatus.CANCELLED

    res2 = desk.limit("A", "BUY", 100.00, 2)
    assert [t.sell_order_id for t in res2.trades] == [second.order_id]
    assert engine.get_order(first.order_id).status is OrderStatus.FILLED


def test_best_price_first_then_fifo(desk):
    desk.limit("A", "SELL", 100.02, 5)
    desk.limit("B", "SELL", 100.01, 5)
    res = desk.limit("C", "BUY", 100.05, 7)
    assert [(t.price_ticks, t.qty) for t in res.trades] == [(10001, 5), (10002, 2)]


def test_trade_price_is_resting_price(desk):
    desk.limit("A", "SELL", 100.00, 5)
    res = desk.limit("B", "BUY", 101.00, 5)
    assert res.trades[0].price_ticks == 10000
    assert res.trades[0].aggressor_side is Side.BUY


def test_partial_fill_rests_remainder(desk, engine):
    desk.limit("A", "SELL", 100.00, 4)
    res = desk.limit("B", "BUY", 100.00, 10)
    assert res.order.status is OrderStatus.PARTIALLY_FILLED
    assert res.order.remaining_qty == 6
    assert engine.book.best_bid() == 10000
    assert engine.book.depth(Side.BUY) == [(10000, 6)]


def test_resting_partial_fill(desk, engine):
    rest = desk.limit("A", "SELL", 100.00, 10)
    desk.limit("B", "BUY", 100.00, 3)
    order = engine.get_order(rest.order_id)
    assert order.status is OrderStatus.PARTIALLY_FILLED and order.remaining_qty == 7
    assert engine.accounts["A"].open_sell_qty == 7


def test_market_order_remainder_cancelled(desk, engine):
    desk.limit("A", "SELL", 100.00, 4)
    res = desk.market("B", "BUY", 10)
    assert sum(t.qty for t in res.trades) == 4
    assert res.order.status is OrderStatus.CANCELLED
    assert engine.book.best_bid() is None, "market remainder must never rest"
    cancels = events_of(engine, EventType.ORDER_CANCELLED)
    assert cancels[-1]["reason"] == "MARKET_REMAINDER" and cancels[-1]["remaining_qty"] == 6


def test_market_order_protection_band(desk, engine):
    desk.limit("A", "SELL", 100.00, 2)
    desk.limit("A", "SELL", 105.00, 2)  # exactly +5%: inside the band
    desk.limit("A", "SELL", 105.01, 2)  # outside the band
    res = desk.market("B", "BUY", 10)
    assert [t.price_ticks for t in res.trades] == [10000, 10500]
    assert engine.book.best_ask() == 10501


def test_market_sell_protection_band_floor(desk, engine):
    # Last is 100.00, so a market sell may trade down to 95.00 and no lower.
    desk.limit("A", "BUY", 95.00, 3)
    desk.limit("A", "BUY", 94.99, 3)
    res = desk.market("B", "SELL", 10)
    assert [t.price_ticks for t in res.trades] == [9500]


def test_limit_price_band(desk):
    assert desk.limit("A", "BUY", 120.00, 1).accepted
    assert desk.limit("A", "SELL", 80.00, 1).accepted
    assert desk.limit("A", "BUY", 120.01, 1).reject_reason is RejectReason.PRICE_BAND
    assert desk.limit("A", "SELL", 79.99, 1).reject_reason is RejectReason.PRICE_BAND


def test_self_trade_prevention_cancels_resting(desk, engine):
    own = desk.limit("A", "SELL", 100.00, 5)
    other = desk.limit("B", "SELL", 100.00, 5)
    res = desk.limit("A", "BUY", 100.00, 3)
    assert engine.get_order(own.order_id).status is OrderStatus.CANCELLED
    assert [t.sell_order_id for t in res.trades] == [other.order_id]
    stp = [c for c in events_of(engine, EventType.ORDER_CANCELLED) if c["reason"] == "SELF_TRADE"]
    assert len(stp) == 1 and stp[0]["order_id"] == own.order_id
    assert all(t.buyer_id != t.seller_id for t in engine.recent_trades)


def test_self_trade_prevention_then_rest(desk, engine):
    desk.limit("A", "SELL", 100.00, 5)
    res = desk.limit("A", "BUY", 100.00, 5)
    assert res.trades == []
    assert engine.book.best_bid() == 10000 and engine.book.best_ask() is None


def test_cancel_own_only(desk, engine):
    res = desk.limit("A", "BUY", 99.00, 5)
    bad = engine.cancel_order("B", res.order_id, desk.tick())
    assert not bad.ok and bad.reject_reason is RejectReason.NOT_OWNER
    ok = engine.cancel_order("A", res.order_id, desk.tick())
    assert ok.ok and engine.book.best_bid() is None
    again = engine.cancel_order("A", res.order_id, desk.tick())
    assert again.reject_reason is RejectReason.ORDER_NOT_OPEN
    missing = engine.cancel_order("A", "nope", desk.tick())
    assert missing.reject_reason is RejectReason.UNKNOWN_ORDER
    assert engine.accounts["A"].open_buy_qty == 0


def test_cancel_all(desk, engine):
    for px in (99.0, 98.0, 97.0):
        desk.limit("A", "BUY", px, 1)
    desk.limit("B", "BUY", 96.0, 1)
    assert engine.cancel_all("A", desk.tick()) == 3
    assert engine.book.depth(Side.BUY) == [(9600, 1)]


def test_tick_grid():
    assert price_to_ticks(100.00) == 10000
    assert price_to_ticks(100.01) == 10001
    assert price_to_ticks(0.07) == 7
    assert price_to_ticks(100.005) is None
    assert price_to_ticks(99.999) is None


def test_invalid_price_and_qty(engine, desk):
    ts = desk.tick()
    assert (
        engine.submit_order("A", Side.BUY, OrderType.LIMIT, 1, 0, ts).reject_reason
        is RejectReason.INVALID_PRICE
    )
    assert (
        engine.submit_order("A", Side.BUY, OrderType.LIMIT, 1, None, desk.tick()).reject_reason
        is RejectReason.INVALID_PRICE
    )
    assert desk.limit("A", "BUY", 100.0, 0).reject_reason is RejectReason.INVALID_QTY
    assert desk.limit("A", "BUY", 100.0, -5).reject_reason is RejectReason.INVALID_QTY
    assert desk.limit("A", "BUY", 100.0, 501).reject_reason is RejectReason.INVALID_QTY
    assert desk.limit("A", "BUY", 100.0, 500).accepted


def test_empty_book(engine, desk):
    snap = engine.market_snapshot()
    assert snap["best_bid"] is None and snap["best_ask"] is None and snap["mid"] is None
    assert snap["bids"] == [] and snap["asks"] == [] and snap["spread"] is None
    assert engine.mark_price() == 10000  # falls back to last price
    res = desk.market("A", "BUY", 5)
    assert res.accepted and res.trades == [] and res.order.status is OrderStatus.CANCELLED
    assert engine.cancel_all("A", desk.tick()) == 0


def test_session_not_running(engine, desk):
    engine.set_state("paused", desk.tick())
    assert desk.limit("A", "BUY", 100.0, 1).reject_reason is RejectReason.SESSION_NOT_RUNNING
    engine.set_state("running", desk.tick())
    assert desk.limit("A", "BUY", 100.0, 1).accepted


def test_unknown_participant(desk):
    assert desk.limit("ZZ", "BUY", 100.0, 1).reject_reason is RejectReason.UNKNOWN_PARTICIPANT


def test_kill_switch_blocks_and_cancels(engine, desk):
    desk.limit("A", "BUY", 99.0, 5)
    desk.limit("A", "SELL", 101.0, 5)
    assert engine.kill_switch("A", desk.tick(), "test") == 2
    assert len(engine.book) == 0
    assert desk.limit("A", "BUY", 99.0, 1).reject_reason is RejectReason.KILL_SWITCHED
    assert engine.reset_kill("A", desk.tick())
    assert desk.limit("A", "BUY", 99.0, 1).accepted


def test_rate_limit(engine):
    engine.add_participant("H", "Human", ParticipantKind.HUMAN, 0)
    results = [
        engine.submit_order("H", Side.BUY, OrderType.LIMIT, 1, 9900, 1000 + i * 10)
        for i in range(6)
    ]
    assert [r.accepted for r in results] == [True] * 5 + [False]
    assert results[-1].reject_reason is RejectReason.RATE_LIMIT
    later = engine.submit_order("H", Side.BUY, OrderType.LIMIT, 1, 9900, 2000)
    assert later.accepted, "the 1-second window slides"


def test_position_limit_counts_open_orders(engine, desk):
    assert desk.limit("A", "BUY", 99.0, 500).accepted
    assert desk.limit("A", "BUY", 99.0, 500).accepted
    res = desk.limit("A", "BUY", 99.0, 1)
    assert res.reject_reason is RejectReason.POSITION_LIMIT
    # Short side is independent and also limited to -1000.
    assert desk.limit("A", "SELL", 101.0, 500).accepted
    assert desk.limit("A", "SELL", 101.0, 500).accepted
    assert desk.limit("A", "SELL", 101.0, 1).reject_reason is RejectReason.POSITION_LIMIT


def test_short_selling_allowed(desk, engine):
    desk.limit("B", "BUY", 100.0, 300)
    res = desk.market("A", "SELL", 300)
    assert res.order.status is OrderStatus.FILLED
    assert engine.accounts["A"].position == -300


def test_insufficient_buying_power():
    config = EngineConfig(starting_cash_cents=50_000)  # 500.00 of cash
    eng = MatchingEngine(config)
    eng.add_participant("A", "A", ParticipantKind.BOT, 0)
    eng.set_state("running", 0)
    ok = eng.submit_order("A", Side.BUY, OrderType.LIMIT, 5, 10000, 1)  # 500.00 notional
    assert ok.accepted
    bad = eng.submit_order("A", Side.BUY, OrderType.LIMIT, 1, 10000, 2)
    assert bad.reject_reason is RejectReason.INSUFFICIENT_BUYING_POWER


def test_events_are_ordered_and_commands_come_first(desk, engine):
    desk.limit("A", "SELL", 100.0, 5)
    desk.limit("B", "BUY", 100.0, 5)
    types = [e.type for e in engine.log.all()]
    seqs = [e.seq for e in engine.log.all()]
    assert seqs == list(range(1, len(seqs) + 1))
    tail = types[-3:]
    assert tail == [EventType.ORDER_SUBMITTED, EventType.ORDER_ACCEPTED, EventType.TRADE]
    rejected = desk.limit("A", "BUY", 0.0, 1)
    assert not rejected.accepted
    assert engine.log.all()[-1].type is EventType.ORDER_REJECTED
    assert engine.log.all()[-1].payload["reason"] == "INVALID_PRICE"


def test_book_never_crossed_simple(desk, engine):
    desk.limit("A", "BUY", 100.05, 5)
    desk.limit("B", "SELL", 100.00, 3)
    desk.limit("C", "SELL", 100.04, 10)
    assert not engine.book.is_crossed()
    assert check_invariants(engine) == []
