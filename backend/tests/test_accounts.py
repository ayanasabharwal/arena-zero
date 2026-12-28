"""Accounts: average-cost P&L on a hand-computed fixture, mark price, limits."""

from __future__ import annotations

from fractions import Fraction

from app.engine.accounts import Account
from app.engine.models import ParticipantKind, RiskLimits, Side

START = 100_000_000  # 1,000,000.00 in cents


def make_account() -> Account:
    return Account("X", "X", ParticipantKind.HUMAN, RiskLimits(), START)


def test_avg_cost_hand_computed_sequence():
    """Hand-computed fixture (prices in currency units):

    buy 10 @ 100.00, buy 10 @ 102.00  -> long 20, avg 101.00
    sell 5 @ 104.00                   -> realised +15.00 (5 x 3.00), long 15, avg 101.00
    sell 25 @ 99.00                   -> close 15: realised -30.00 (total -15.00); short 10 @ 99.00
    buy 10 @ 97.00                    -> close 10: realised +20.00 (total +5.00); flat
    """
    a = make_account()
    a.apply_fill(Side.BUY, 10000, 10)
    a.apply_fill(Side.BUY, 10200, 10)
    assert a.position == 20 and a.avg_cost == 10100
    assert a.unrealised(10300) == 20 * 200  # +40.00 at a mark of 103.00
    a.apply_fill(Side.SELL, 10400, 5)
    assert a.realised == 1500 and a.position == 15 and a.avg_cost == 10100
    a.apply_fill(Side.SELL, 9900, 25)
    assert a.realised == -1500
    assert a.position == -10 and a.avg_cost == 9900
    assert a.unrealised(9800) == 1000  # short 10 from 99 marked at 98 -> +10.00
    a.apply_fill(Side.BUY, 9700, 10)
    assert a.position == 0 and a.realised == 500 and a.avg_cost == 0
    assert a.cash - START == 500, "flat: cash change equals realised P&L"


def test_fractional_average_cost_is_exact():
    a = make_account()
    a.apply_fill(Side.BUY, 10000, 1)
    a.apply_fill(Side.BUY, 10001, 2)
    assert a.avg_cost == Fraction(30002, 3)
    a.apply_fill(Side.SELL, 10002, 3)
    assert a.position == 0
    assert a.realised == a.cash - START == 4  # 3 x 100.02 - (100.00 + 2 x 100.01)


def test_pnl_identity_with_half_tick_mark():
    a = make_account()
    a.apply_fill(Side.SELL, 10010, 7)
    mark = Fraction(20001, 2)  # 100.005
    assert a.total_pnl(mark) == (a.cash - START) + a.position * mark


def test_snapshot_formats_money():
    a = make_account()
    a.apply_fill(Side.BUY, 10000, 10)
    snap = a.snapshot(10050)
    assert snap["cash"] == 999_000.00
    assert snap["unrealised_pnl"] == 5.00
    assert snap["position"] == 10 and snap["avg_cost"] == 100.0
