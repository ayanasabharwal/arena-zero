"""Surveillance: section 7 acceptance across seeds, every rule, and the kill switch."""

from __future__ import annotations

import pytest

from app.engine.events import EventType
from app.engine.matching import MatchingEngine
from app.engine.models import (
    EngineConfig,
    OrderType,
    ParticipantKind,
    RejectReason,
    RiskLimits,
    Side,
)
from app.engine.session import Session, preset_config
from app.surveillance.engine import SurveillanceEngine
from app.surveillance.rules import Rule, Severity, SurveillanceParams

SEEDS = range(1, 11)


@pytest.fixture(scope="module")
def demo_runs() -> dict[int, Session]:
    """The default 3-minute demo session for seeds 1-10 (run once, shared by tests)."""
    runs = {}
    for seed in SEEDS:
        session = Session(preset_config("demo", seed=seed, duration_s=180))
        session.run_to_end()
        runs[seed] = session
    return runs


def test_spoofer_flagged_in_every_seeded_run(demo_runs):
    for seed, session in demo_runs.items():
        hits = [
            a
            for a in session.surveillance.alerts
            if a.participant_id == "spoofer-1" and a.rule is Rule.SPOOFING
        ]
        assert hits, f"seed {seed}: spoofer was never flagged"


def test_spoofer_kill_switched_in_at_least_8_of_10(demo_runs):
    killed = sum(1 for s in demo_runs.values() if "spoofer-1" in s.engine.killed)
    assert killed >= 8, f"kill switch fired in only {killed}/10 runs"


def test_honest_bots_get_zero_critical_alerts(demo_runs):
    for seed, session in demo_runs.items():
        bad = [
            a
            for a in session.surveillance.alerts
            if a.severity is Severity.CRITICAL and a.participant_id != "spoofer-1"
        ]
        assert bad == [], f"seed {seed}: {[a.explanation for a in bad]}"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_honest_bots_clean_in_chaos(seed):
    session = Session(preset_config("chaos", seed=seed, duration_s=180))
    session.run_to_end()
    bad = [
        a
        for a in session.surveillance.alerts
        if a.severity is Severity.CRITICAL and a.participant_id != "spoofer-1"
    ]
    assert bad == []


def test_kill_switch_blocks_orders_and_admin_can_reset(demo_runs):
    session = demo_runs[1]
    assert "spoofer-1" in session.engine.killed
    assert session.engine.accounts["spoofer-1"].open_orders == {}
    session.status = "running"
    session.engine.set_state("running", session.clock_ms)
    res = session.submit("spoofer-1", Side.BUY, OrderType.LIMIT, 1, 9_000)
    assert res.reject_reason is RejectReason.KILL_SWITCHED
    assert session.reset_kill("spoofer-1")
    assert session.submit("spoofer-1", Side.BUY, OrderType.LIMIT, 1, 9_000).accepted


def test_report_explains_who_was_caught(demo_runs):
    report = demo_runs[1].report()["surveillance"]
    assert any("Spoofer 1 was kill-switched" in line for line in report["summary"])
    row = next(p for p in report["participants"] if p["participant_id"] == "spoofer-1")
    # one CRITICAL from the spoofing rule (kill switch); the adaptive layer may add a review alert
    assert row["kill_switched"] and row["alerts"]["CRITICAL"] >= 1
    assert row["honest"] is False and row["attack"] == "spoofing"
    assert report["timeline"][0]["evidence"]["opposite_side_trade_ids"]


# ---- hand-built scenarios for each rule ---------------------------------------------------------
class Lab:
    """An engine + surveillance pair with a warmed-up median order size of 10."""

    def __init__(self, params: SurveillanceParams | None = None) -> None:
        self.engine = MatchingEngine(EngineConfig())
        for pid in ("mm", "x", "y"):
            self.engine.add_participant(pid, pid.upper(), ParticipantKind.BOT, 0)
        self.engine.set_state("running", 0)
        self.surv = SurveillanceEngine(self.engine, params)
        self.ts = 0
        for i in range(30):  # warm up the median order size (10) with resting liquidity
            side = Side.BUY if i % 2 == 0 else Side.SELL
            price = 9_990 - i if side is Side.BUY else 10_010 + i
            self.advance(100)  # stay under the 20 orders/s bot rate limit
            self.order("mm", side, 10, price)
        self.advance(1000)
        assert self.surv._median == 10

    def advance(self, ms: int) -> None:
        self.ts += ms

    def order(self, pid: str, side: Side, qty: int, price: int | None = None):
        self.ts += 1
        kind = OrderType.LIMIT if price is not None else OrderType.MARKET
        res = self.engine.submit_order(pid, side, kind, qty, price, self.ts)
        self.surv.process_new_events()
        return res

    def cancel(self, pid: str, order_id: str) -> None:
        self.ts += 1
        self.engine.cancel_order(pid, order_id, self.ts)
        self.surv.process_new_events()

    def alerts(self, rule: Rule) -> list:
        return [a for a in self.surv.alerts if a.rule is rule]


def spoof_once(lab: Lab, hold_ms: int = 1500, trade: bool = True):
    big = lab.order("x", Side.BUY, 100, 9_985)  # 10x median, 5 ticks under the 9990 bid
    if trade:
        lab.order("x", Side.SELL, 5)  # real trade on the other side
    lab.advance(hold_ms)
    lab.cancel("x", big.order_id)
    lab.advance(5000)


def test_spoofing_warn_then_critical_kill():
    lab = Lab()
    spoof_once(lab)
    spoof_once(lab)
    sev = [a.severity for a in lab.alerts(Rule.SPOOFING)]
    assert sev == [Severity.WARN, Severity.WARN]
    spoof_once(lab)
    sev = [a.severity for a in lab.alerts(Rule.SPOOFING)]
    assert sev[-1] is Severity.CRITICAL
    assert "x" in lab.engine.killed
    assert lab.order("x", Side.BUY, 1, 9_000).reject_reason is RejectReason.KILL_SWITCHED
    kill_events = [e for e in lab.engine.log.all() if e.type is EventType.KILL_SWITCH]
    assert kill_events[0].payload["alert_id"] == lab.alerts(Rule.SPOOFING)[-1].alert_id


def test_no_spoofing_without_opposite_trade_or_when_held_long():
    lab = Lab()
    spoof_once(lab, trade=False)
    spoof_once(lab, hold_ms=3500)
    assert lab.alerts(Rule.SPOOFING) == []


def test_spoof_window_resets_after_60s():
    lab = Lab()
    spoof_once(lab)
    spoof_once(lab)
    lab.advance(61_000)
    spoof_once(lab)
    assert [a.severity for a in lab.alerts(Rule.SPOOFING)] == [Severity.WARN] * 3
    assert "x" not in lab.engine.killed


def test_layering_warn():
    lab = Lab()
    ids = [lab.order("x", Side.SELL, 20, px).order_id for px in (10_050, 10_051, 10_052)]
    lab.advance(1000)
    for oid in ids:
        lab.cancel("x", oid)
    alerts = lab.alerts(Rule.LAYERING)
    assert len(alerts) == 1 and alerts[0].severity is Severity.WARN
    assert alerts[0].evidence["total_qty"] == 60


def test_position_limit_warn_and_info():
    lab = Lab()
    lab.engine.accounts["y"].limits = RiskLimits(position_limit=100, max_order_qty=500)
    lab.order("x", Side.SELL, 95, 10_000)
    lab.order("y", Side.BUY, 95, 10_000)
    lab.surv.on_tick(lab.ts)
    warn = lab.alerts(Rule.POSITION_LIMIT)
    assert warn and warn[0].severity is Severity.WARN
    lab.order("y", Side.BUY, 10, 10_000)  # 95 + 10 > 100
    info = [a for a in lab.alerts(Rule.POSITION_LIMIT) if a.severity is Severity.INFO]
    assert len(info) == 1


def test_loss_limit_critical_kill():
    lab = Lab(SurveillanceParams(loss_limit=10))
    lab.order("y", Side.BUY, 50)  # lifts five ask levels, average 100.15
    lab.order("y", Side.SELL, 50)  # hits five bid levels, average 99.86: realised -14.50
    lab.surv.on_tick(lab.ts)
    loss = lab.alerts(Rule.LOSS_LIMIT)
    assert loss and loss[0].severity is Severity.CRITICAL and loss[0].kill_switch
    assert loss[0].evidence["pnl"] == -14.5
    assert "y" in lab.engine.killed


def test_order_to_trade_ratio_warn():
    lab = Lab()
    for i in range(55):
        lab.ts += 300  # stays under the rate limit
        lab.order("x", Side.BUY, 1, 9_900 - (i % 5))
    lab.surv.on_tick(lab.ts)
    otr = lab.alerts(Rule.ORDER_TO_TRADE)
    assert len(otr) == 1 and otr[0].evidence["orders_60s"] > 50


def test_self_trade_cancels_are_not_spoofing():
    lab = Lab()
    for _ in range(3):
        lab.order("x", Side.BUY, 100, 9_985)
        lab.order("x", Side.SELL, 5)
        lab.order("x", Side.SELL, 100, 9_985)  # crosses own bid: STP cancels it, not the user
        lab.advance(5000)
    assert lab.alerts(Rule.SPOOFING) == []
