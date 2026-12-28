"""Surveillance and risk engine: consumes the event log, raises alerts, fires the kill switch."""

from __future__ import annotations

import statistics
from collections import Counter, deque

from app.engine.events import Event, EventType
from app.engine.matching import MatchingEngine
from app.surveillance.rules import (
    Alert,
    LayerCandidate,
    Rule,
    Severity,
    SurveillanceParams,
    TrackedOrder,
)


def fmt_clock(ts_ms: int) -> str:
    """Session time as m:ss."""
    s = ts_ms // 1000
    return f"{s // 60}:{s % 60:02d}"


class SurveillanceEngine:
    """Reads new events after every engine command (never in the middle of one).

    ``exempt`` participants (the hidden news participant) are not monitored.
    """

    def __init__(
        self,
        engine: MatchingEngine,
        params: SurveillanceParams | None = None,
        exempt: set[str] | None = None,
        enforce: bool = True,
    ) -> None:
        self.engine = engine
        # With enforce=False alerts are still raised but nobody is kill-switched (benchmark mode).
        self.enforce = enforce
        self.params = params or SurveillanceParams()
        self.exempt = set(exempt or ())
        self.alerts: list[Alert] = []
        self._cursor = 0
        self._orders: dict[str, TrackedOrder] = {}
        self._live: dict[str, dict[str, TrackedOrder]] = {}
        self._sizes: deque[int] = deque(maxlen=self.params.median_sample_size)
        self._median: float | None = None
        self._spoof_hits: dict[str, deque[int]] = {}
        self._order_ts: dict[str, deque[int]] = {}
        self._fill_ts: dict[str, deque[int]] = {}
        self._layers: list[LayerCandidate] = []
        self._position_armed: dict[str, bool] = {}
        self._last_info_ts: dict[str, int] = {}
        self._last_otr_ts: dict[str, int] = {}
        self._next_otr_check = 0
        self._killed: set[str] = set()

    # ---- driving -------------------------------------------------------------------------------
    def process_new_events(self) -> list[Alert]:
        """Consume every event appended since the last call. Returns alerts raised."""
        raised: list[Alert] = []
        while self._cursor < self.engine.log.last_seq:
            batch = self.engine.log.since(self._cursor)
            self._cursor = self.engine.log.last_seq
            for event in batch:
                raised.extend(self._on_event(event))
        return raised

    def on_tick(self, ts_ms: int) -> list[Alert]:
        """Periodic checks that depend on prices, not on a specific event."""
        raised = self.process_new_events()
        mark = self.engine.mark_price()
        for pid, account in self.engine.accounts.items():
            if pid in self.exempt:
                continue
            pnl = float(account.total_pnl(mark)) / 100
            if pnl < -self.params.loss_limit and pid not in self._killed:
                raised.append(
                    self._raise(
                        ts_ms,
                        pid,
                        Rule.LOSS_LIMIT,
                        Severity.CRITICAL,
                        f"P&L {pnl:,.2f} is below the loss limit of "
                        f"-{self.params.loss_limit:,.0f}. Kill switch activated.",
                        {"pnl": round(pnl, 2), "loss_limit": -self.params.loss_limit},
                        kill=True,
                    )
                )
            raised.extend(self._check_position(ts_ms, pid))
        if ts_ms >= self._next_otr_check:
            self._next_otr_check = ts_ms + self.params.otr_check_every_ms
            for pid in list(self._order_ts):
                raised.extend(self._check_otr(ts_ms, pid))
            self._prune(ts_ms)
        raised.extend(self.process_new_events())
        return raised

    # ---- event handling ------------------------------------------------------------------------
    def _on_event(self, event: Event) -> list[Alert]:
        p = event.payload
        t = event.type
        pid = p.get("participant_id")
        if t is EventType.KILL_SWITCH:
            self._killed.add(pid)
            return []
        if t is EventType.KILL_RESET:
            self._killed.discard(pid)
            self._spoof_hits.pop(pid, None)
            return []
        if t is EventType.ORDER_ACCEPTED and pid not in self.exempt:
            return self._on_accepted(event)
        if t is EventType.TRADE:
            self._on_trade(event)
            return []
        if t is EventType.ORDER_CANCELLED and pid not in self.exempt:
            return self._on_cancelled(event)
        if (
            t is EventType.ORDER_REJECTED
            and p.get("reason") == "POSITION_LIMIT"
            and pid not in self.exempt
        ):
            return self._on_position_reject(event)
        return []

    def _on_accepted(self, event: Event) -> list[Alert]:
        p = event.payload
        pid = p["participant_id"]
        self._order_ts.setdefault(pid, deque()).append(event.ts_ms)
        median = self._median
        self._sizes.append(p["qty"])
        if len(self._sizes) >= self.params.median_min_samples:
            self._median = statistics.median(self._sizes)
        if p["type"] != "LIMIT":
            return []
        price = p["price_ticks"]
        touch_bid, touch_ask = p.get("touch_bid"), p.get("touch_ask")
        if p["side"] == "BUY":
            same, opposite = touch_bid, touch_ask
            distance = same - price if same is not None else None
            marketable = opposite is not None and price >= opposite
        else:
            same, opposite = touch_ask, touch_bid
            distance = price - same if same is not None else None
            marketable = opposite is not None and price <= opposite
        tracked = TrackedOrder(
            order_id=p["order_id"],
            participant_id=pid,
            side=p["side"],
            price_ticks=price,
            qty=p["qty"],
            placed_ts_ms=event.ts_ms,
            median_at_placement=median,
            distance_from_touch=distance,
            marketable=marketable,
        )
        self._orders[tracked.order_id] = tracked
        self._live.setdefault(pid, {})[tracked.order_id] = tracked
        if not marketable:
            return self._check_layer_forming(event.ts_ms, pid, p["side"])
        return []

    def _on_trade(self, event: Event) -> None:
        p = event.payload
        for pid, side, order_id in (
            (p["buyer_id"], "BUY", p["buy_order_id"]),
            (p["seller_id"], "SELL", p["sell_order_id"]),
        ):
            if pid in self.exempt:
                continue
            self._fill_ts.setdefault(pid, deque()).append(event.ts_ms)
            tracked = self._orders.get(order_id)
            if tracked is not None:
                tracked.filled += p["qty"]
                if tracked.filled >= tracked.qty:
                    self._retire(tracked)
            # Any of this participant's live orders on the *other* side saw an opposite trade.
            for order in self._live_orders(pid):
                if order.side != side:
                    order.opposite_trades.append(p["trade_id"])

    def _on_cancelled(self, event: Event) -> list[Alert]:
        p = event.payload
        tracked = self._orders.get(p["order_id"])
        if tracked is None:
            return []
        self._retire(tracked)
        tracked.cancelled_ts_ms = event.ts_ms
        tracked.cancel_reason = p["reason"]
        if p["reason"] != "USER":
            # Self-trade prevention and kill-switch cancels are not the participant's choice.
            return []
        alerts: list[Alert] = []
        lifetime = event.ts_ms - tracked.placed_ts_ms
        prm = self.params
        if (
            tracked.is_large(prm.spoof_size_multiple)
            and not tracked.marketable
            and tracked.distance_from_touch is not None
            and tracked.distance_from_touch >= prm.spoof_min_distance_ticks
            and lifetime <= prm.spoof_max_lifetime_ms
            and lifetime <= prm.spoof_pattern_window_ms
            and tracked.filled < prm.spoof_max_fill_ratio * tracked.qty
            and tracked.opposite_trades
        ):
            alerts.append(self._spoof_hit(event.ts_ms, tracked, lifetime))
        alerts.extend(self._check_layer_cancel(event.ts_ms, tracked))
        return alerts

    def _on_position_reject(self, event: Event) -> list[Alert]:
        p = event.payload
        pid = p["participant_id"]
        last = self._last_info_ts.get(pid)
        if last is not None and event.ts_ms - last < self.params.position_info_throttle_ms:
            return []
        self._last_info_ts[pid] = event.ts_ms
        account = self.engine.accounts[pid]
        return [
            self._raise(
                event.ts_ms,
                pid,
                Rule.POSITION_LIMIT,
                Severity.INFO,
                f"{p['side']} {p['qty']} rejected: it would take the worst-case position past "
                f"±{account.limits.position_limit}.",
                {"order_id": p["order_id"], "position": account.position, "qty": p["qty"]},
            )
        ]

    # ---- rule 1: spoofing ----------------------------------------------------------------------
    def _spoof_hit(self, ts_ms: int, order: TrackedOrder, lifetime: int) -> Alert:
        prm = self.params
        hits = self._spoof_hits.setdefault(order.participant_id, deque())
        while hits and hits[0] <= ts_ms - prm.spoof_critical_window_ms:
            hits.popleft()
        hits.append(ts_ms)
        count = len(hits)
        critical = count >= prm.spoof_critical_count
        evidence = {
            "order_id": order.order_id,
            "side": order.side,
            "price": order.price_ticks / 100,
            "qty": order.qty,
            "median_order_qty": order.median_at_placement,
            "size_multiple": (
                round(order.qty / order.median_at_placement, 1)
                if order.median_at_placement
                else None
            ),
            "ticks_from_touch": order.distance_from_touch,
            "placed_ts_ms": order.placed_ts_ms,
            "cancelled_ts_ms": ts_ms,
            "lifetime_ms": lifetime,
            "filled_qty": order.filled,
            "opposite_side_trade_ids": order.opposite_trades,
            "occurrences_in_60s": count,
        }
        opposite = "sold" if order.side == "BUY" else "bought"
        base = (
            f"Placed {order.side} {order.qty} at {order.price_ticks / 100:.2f} "
            f"({evidence['size_multiple']}x median size, "
            f"{order.distance_from_touch} ticks from the touch), {opposite} on the other side "
            f"while it rested, then cancelled it after "
            f"{lifetime / 1000:.1f}s with {order.filled} filled."
        )
        if critical:
            return self._raise(
                ts_ms,
                order.participant_id,
                Rule.SPOOFING,
                Severity.CRITICAL,
                f"{base} Spoofing pattern #{count} within 60s. Kill switch activated.",
                evidence,
                kill=True,
            )
        return self._raise(
            ts_ms,
            order.participant_id,
            Rule.SPOOFING,
            Severity.WARN,
            f"{base} Possible spoofing (occurrence {count} in 60s).",
            evidence,
        )

    # ---- rule 2: layering ----------------------------------------------------------------------
    def _live_orders(self, pid: str) -> list[TrackedOrder]:
        return list(self._live.get(pid, {}).values())

    def _retire(self, order: TrackedOrder) -> None:
        order.live = False
        self._live.get(order.participant_id, {}).pop(order.order_id, None)

    def _prune(self, ts_ms: int) -> None:
        """Forget finished orders that no rule can still look at."""
        horizon = ts_ms - 15_000
        referenced = {oid for c in self._layers for oid in c.order_ids}
        self._orders = {
            oid: o
            for oid, o in self._orders.items()
            if o.live or o.placed_ts_ms >= horizon or oid in referenced
        }

    def _check_layer_forming(self, ts_ms: int, pid: str, side: str) -> list[Alert]:
        if self._median is None:
            return []
        live = [o for o in self._live_orders(pid) if o.side == side and not o.marketable]
        levels = {o.price_ticks for o in live}
        total = sum(o.qty - o.filled for o in live)
        prm = self.params
        if len(levels) < prm.layer_min_levels or total < prm.layer_size_multiple * self._median:
            return []
        ids = frozenset(o.order_id for o in live)
        if any(
            c.order_ids <= ids and not c.reported for c in self._layers if c.participant_id == pid
        ):
            return []
        self._layers.append(LayerCandidate(pid, side, ids, total, ts_ms))
        return []

    def _check_layer_cancel(self, ts_ms: int, order: TrackedOrder) -> list[Alert]:
        alerts: list[Alert] = []
        prm = self.params
        for cand in self._layers:
            if cand.reported or order.order_id not in cand.order_ids:
                continue
            members = sorted(
                (self._orders[o] for o in cand.order_ids if o in self._orders),
                key=lambda o: (o.placed_ts_ms, o.price_ticks, o.qty),
            )
            quick = [
                o
                for o in members
                if o.cancel_reason == "USER"
                and o.cancelled_ts_ms is not None
                and o.cancelled_ts_ms - o.placed_ts_ms <= prm.layer_max_lifetime_ms
            ]
            cancelled_qty = sum(o.qty - o.filled for o in quick)
            if cancelled_qty <= prm.layer_cancel_share * cand.total_qty:
                continue
            cand.reported = True
            alerts.append(
                self._raise(
                    ts_ms,
                    cand.participant_id,
                    Rule.LAYERING,
                    Severity.WARN,
                    f"{len({o.price_ticks for o in members})} {cand.side} orders on different "
                    f"levels (total {cand.total_qty}) were mostly cancelled within "
                    f"{prm.layer_max_lifetime_ms / 1000:.0f}s. Possible layering.",
                    {
                        "order_ids": [
                            o.order_id
                            for o in sorted(members, key=lambda o: (o.placed_ts_ms, o.price_ticks))
                        ],
                        "prices": sorted({o.price_ticks / 100 for o in members}),
                        "total_qty": cand.total_qty,
                        "cancelled_qty": cancelled_qty,
                        "median_order_qty": self._median,
                    },
                )
            )
        self._layers = [
            c for c in self._layers if not c.reported and ts_ms - c.formed_ts_ms < 10_000
        ]
        return alerts

    # ---- rules 3 and 5 -------------------------------------------------------------------------
    def _check_position(self, ts_ms: int, pid: str) -> list[Alert]:
        account = self.engine.accounts[pid]
        limit = account.limits.position_limit
        armed = self._position_armed.get(pid, True)
        if armed and abs(account.position) > self.params.position_warn_fraction * limit:
            self._position_armed[pid] = False
            return [
                self._raise(
                    ts_ms,
                    pid,
                    Rule.POSITION_LIMIT,
                    Severity.WARN,
                    f"Position {account.position:+d} is above 90% of the ±{limit} limit.",
                    {"position": account.position, "limit": limit},
                )
            ]
        if not armed and abs(account.position) <= self.params.position_rearm_fraction * limit:
            self._position_armed[pid] = True
        return []

    def _check_otr(self, ts_ms: int, pid: str) -> list[Alert]:
        prm = self.params
        orders = self._order_ts.get(pid, deque())
        fills = self._fill_ts.get(pid, deque())
        for window in (orders, fills):
            while window and window[0] <= ts_ms - prm.otr_window_ms:
                window.popleft()
        last = self._last_otr_ts.get(pid)
        if last is not None and ts_ms - last < prm.otr_window_ms:
            return []
        ratio = len(orders) / max(1, len(fills))
        if len(orders) <= prm.otr_max_ratio or ratio <= prm.otr_max_ratio:
            return []
        self._last_otr_ts[pid] = ts_ms
        return [
            self._raise(
                ts_ms,
                pid,
                Rule.ORDER_TO_TRADE,
                Severity.WARN,
                f"{len(orders)} orders but only {len(fills)} fills in the last 60s "
                f"(ratio {ratio:.0f}, limit {prm.otr_max_ratio:.0f}).",
                {"orders_60s": len(orders), "fills_60s": len(fills), "ratio": round(ratio, 1)},
            )
        ]

    # ---- alerts, kill switch and report --------------------------------------------------------
    def _raise(
        self,
        ts_ms: int,
        pid: str,
        rule: Rule,
        severity: Severity,
        explanation: str,
        evidence: dict,
        kill: bool = False,
    ) -> Alert:
        account = self.engine.accounts.get(pid)
        alert = Alert(
            alert_id=f"AL-{len(self.alerts) + 1:04d}",
            ts_ms=ts_ms,
            participant_id=pid,
            display_name=account.display_name if account else pid,
            rule=rule,
            severity=severity,
            explanation=explanation,
            evidence=evidence,
            kill_switch=kill and self.enforce,
        )
        self.alerts.append(alert)
        self.engine.log.append(ts_ms, EventType.ALERT_RAISED, alert.to_dict())
        if kill and self.enforce and pid not in self._killed:
            self._killed.add(pid)
            self.engine.kill_switch(pid, ts_ms, f"{rule.value}: {severity.value}", alert.alert_id)
        return alert

    def report(self) -> dict:
        """End-of-session surveillance report: per-participant counts, timeline and a summary."""
        per: dict[str, dict] = {}
        for pid, account in self.engine.accounts.items():
            if pid in self.exempt:
                continue
            mine = [a for a in self.alerts if a.participant_id == pid]
            sev = Counter(a.severity.value for a in mine)
            per[pid] = {
                "participant_id": pid,
                "display_name": account.display_name,
                "kind": account.kind.value,
                "bot_type": account.meta.get("bot_type"),
                "honest": account.meta.get("honest", True),
                "attack": account.meta.get("attack"),
                "alerts": {s.value: sev.get(s.value, 0) for s in Severity},
                "rules": dict(Counter(a.rule.value for a in mine)),
                "kill_switched": pid in self.engine.killed or any(a.kill_switch for a in mine),
            }
        summary: list[str] = []
        for pid, row in per.items():
            kills = [a for a in self.alerts if a.participant_id == pid and a.kill_switch]
            if kills:
                k = kills[0]
                summary.append(
                    f"{row['display_name']} was kill-switched at {fmt_clock(k.ts_ms)} for "
                    f"{k.rule.value.replace('_', ' ')} ({row['alerts']['WARN']} warnings, "
                    f"{row['alerts']['CRITICAL']} critical)."
                )
        for row in per.values():
            if not row["kill_switched"] and row["alerts"]["WARN"]:
                rules = ", ".join(sorted(row["rules"]))
                summary.append(
                    f"{row['display_name']} had {row['alerts']['WARN']} warning(s) ({rules}) "
                    "but stayed within hard limits."
                )
        if not any(row["kill_switched"] for row in per.values()):
            summary.append("Nobody breached a hard limit; no kill switch fired.")
        return {
            "participants": list(per.values()),
            "timeline": [a.to_dict() for a in self.alerts],
            "summary": summary,
            "totals": dict(Counter(a.severity.value for a in self.alerts)),
            "params": self.params.to_dict(),
        }
