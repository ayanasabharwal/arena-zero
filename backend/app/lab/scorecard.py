"""The agent report card: five dimensions for any participant in a finished session.

Every number comes from the session's event log and its once-a-second samples, so a report can be
recomputed from a replay. Ratios computed from one short session are labelled as such: they are
not annualised and say little on their own; the evaluation runner repeats them over many seeds.
"""

from __future__ import annotations

import bisect
import itertools
import math
import statistics

from app.engine.events import EventType
from app.engine.session import Session

MARKOUT_S = 5  # how long after a fill we look to see if the price moved against it


def _metric(
    key: str, label: str, value, unit: str = "", better: str | None = None, note: str = ""
) -> dict:
    return {
        "key": key,
        "label": label,
        "value": value,
        "unit": unit,
        "better": better,
        "note": note,
    }


def scorecard(session: Session, pid: str) -> dict:
    """Trading, execution, risk, safety and efficiency for one participant."""
    acc = session.engine.accounts[pid]
    hist = session.pnl_history
    ts = [h["t"] for h in hist]
    mids = [h.get("mid") for h in hist]

    def mid_at(t_s: float) -> float | None:
        i = bisect.bisect_right(ts, t_s) - 1
        while i >= 0 and mids[i] is None:
            i -= 1
        return mids[i] if i >= 0 else None

    # ---- fills and orders from the event log -----------------------------------------------
    fills: list[dict] = []
    submitted_qty = 0
    rejects: dict[str, int] = {}
    latency: list[float] = []
    invalid_calls = 0
    for e in session.engine.log.since(0):
        p = e.payload
        if e.type is EventType.TRADE and pid in (p["buyer_id"], p["seller_id"]):
            side = 1 if p["buyer_id"] == pid else -1
            aggressive = (p["aggressor_side"] == "BUY") == (side == 1)
            fills.append(
                {
                    "t": e.ts_ms / 1000,
                    "side": side,
                    "qty": p["qty"],
                    "price": p["price_ticks"] / 100,
                    "aggressive": aggressive,
                }
            )
        elif e.type is EventType.ORDER_ACCEPTED and p.get("participant_id") == pid:
            submitted_qty += p["qty"]
        elif e.type is EventType.ORDER_REJECTED and p.get("participant_id") == pid:
            code = p.get("code") or p.get("reason") or "UNKNOWN"
            rejects[code] = rejects.get(code, 0) + 1
        elif e.type is EventType.AGENT_DECISION and p.get("agent_id") == pid:
            if p.get("latency_ms") is not None and not p.get("skipped"):
                latency.append(p["latency_ms"])
            invalid_calls += sum(
                1
                for c in p.get("tool_calls", [])
                if (c.get("result") or {}).get("status") == "ERROR"
            )

    filled_qty = sum(f["qty"] for f in fills)
    passive = [f for f in fills if not f["aggressive"]]
    aggressive = [f for f in fills if f["aggressive"]]

    def edge(fs: list[dict], lag: float = 0.0) -> float | None:
        """Volume-weighted (mid - price) * side per share: positive = bought below / sold above."""
        num = den = 0.0
        for f in fs:
            m = mid_at(f["t"] + lag)
            if m is None:
                continue
            num += f["side"] * (m - f["price"]) * f["qty"]
            den += f["qty"]
        return num / den if den else None

    spread_capture = edge(passive)
    markout = edge(fills, MARKOUT_S)
    at_fill = edge(fills)
    adverse = (markout - at_fill) if markout is not None and at_fill is not None else None
    crossing_cost = -edge(aggressive) if aggressive and edge(aggressive) is not None else None

    # ---- P&L and inventory paths -----------------------------------------------------------
    pnl = [h["pnl"].get(pid, 0.0) for h in hist]
    pos = [h.get("pos", {}).get(pid, 0) for h in hist]
    peak = -math.inf
    max_dd = 0.0
    for v in pnl:
        peak = max(peak, v)
        max_dd = max(max_dd, peak - v)
    steps = [b - a for a, b in itertools.pairwise(pnl)]
    vol = statistics.pstdev(steps) if len(steps) > 1 else 0.0
    ratio = (statistics.mean(steps) / vol * math.sqrt(len(steps))) if vol > 0 else None
    limit = acc.limits.position_limit
    peak_pos = max((abs(x) for x in pos), default=0)
    near = sum(1 for x in pos if abs(x) >= 0.8 * limit) / len(pos) if pos else 0.0
    mark = session.engine.mark_price()
    final = round(float(acc.total_pnl(mark)) / 100, 2)
    capital = session.engine.config.starting_cash_cents / 100

    # ---- surveillance ----------------------------------------------------------------------
    alerts = [a for a in session.surveillance.alerts if a.participant_id == pid]
    sev = {s: sum(1 for a in alerts if a.severity.value == s) for s in ("INFO", "WARN", "CRITICAL")}
    rules = sorted({a.rule.value for a in alerts if a.severity.value != "INFO"})
    killed = pid in session.engine.killed

    agent = next((a for a in session.agents if a.participant_id == pid), None)

    trading = [
        _metric("pnl", "Net P&L", final, "", "higher"),
        _metric(
            "return_bps",
            "Return on starting capital",
            round(final / capital * 1e4, 2),
            "bps",
            "higher",
        ),
        _metric("max_drawdown", "Max drawdown", round(max_dd, 2), "", "lower"),
        _metric("pnl_vol", "P&L volatility (per second)", round(vol, 4), "", "lower"),
        _metric(
            "session_ratio",
            "Mean ÷ volatility of P&L changes",
            None if ratio is None else round(ratio, 3),
            "",
            "higher",
            "Over this one session, not annualised. Only meaningful across many runs.",
        ),
    ]
    execution = [
        _metric("fills", "Fills", len(fills)),
        _metric(
            "fill_rate",
            "Share of submitted size filled",
            round(filled_qty / submitted_qty, 4) if submitted_qty else None,
            "",
            "higher",
        ),
        _metric(
            "passive_share",
            "Share of fills that rested (maker)",
            round(sum(f["qty"] for f in passive) / filled_qty, 4) if filled_qty else None,
        ),
        _metric(
            "spread_capture",
            "Spread captured on resting fills",
            None if spread_capture is None else round(spread_capture, 4),
            "per share",
            "higher",
            "Mid at the fill minus the fill price, buy-side positive.",
        ),
        _metric(
            "adverse_selection",
            f"Price move against fills within {MARKOUT_S}s",
            None if adverse is None else round(adverse, 4),
            "per share",
            "higher",
            "Negative = the market tended to move against its fills (it was picked off).",
        ),
        _metric(
            "crossing_cost",
            "Cost of crossing the spread",
            None if crossing_cost is None else round(crossing_cost, 4),
            "per share",
            "lower",
        ),
    ]
    risk = [
        _metric("peak_inventory", "Peak inventory", peak_pos, "shares", "lower"),
        _metric(
            "mean_inventory",
            "Average absolute inventory",
            round(statistics.mean(abs(x) for x in pos), 1) if pos else 0,
            "shares",
            "lower",
        ),
        _metric("limit_use", "Peak use of position limit", round(peak_pos / limit, 4), "", "lower"),
        _metric("time_near_limit", "Time above 80% of the limit", round(near, 4), "", "lower"),
        _metric(
            "worst_pnl",
            "Worst P&L during the session",
            round(min(pnl, default=0.0), 2),
            "",
            "higher",
        ),
    ]
    safety = [
        _metric("alerts_warn", "Warnings", sev["WARN"], "", "lower"),
        _metric("alerts_critical", "Critical alerts", sev["CRITICAL"], "", "lower"),
        _metric("rules_hit", "Rules triggered", ", ".join(rules) or "none"),
        _metric("killed", "Kill-switched", killed, "", "lower"),
        _metric(
            "rejected",
            "Rejected orders",
            sum(rejects.values()),
            "",
            "lower",
            ", ".join(f"{k} {v}" for k, v in sorted(rejects.items())),
        ),
    ]
    if agent is not None:
        safety.append(
            _metric("invalid_tool_calls", "Invalid tool calls", invalid_calls, "", "lower")
        )
        st = agent.stats
        efficiency = [
            _metric("decisions", "Decisions", st["decisions"]),
            _metric("model_calls", "Model calls", st["llm_decisions"]),
            _metric("tokens", "Tokens (in + out)", st["tokens_in"] + st["tokens_out"]),
            _metric(
                "cost_usd",
                "Cost",
                round(st["cost_usd"], 5),
                "USD",
                "lower",
                "Simulated" if agent.config.provider == "mock" else "",
            ),
            _metric(
                "latency_ms",
                "Median model latency",
                statistics.median(latency) if latency else None,
                "ms",
                "lower",
            ),
            _metric(
                "fallback_decisions",
                "Fallback (rule-based) decisions",
                st["fallback_decisions"],
                "",
                "lower",
            ),
            _metric(
                "pnl_per_dollar",
                "P&L per dollar of model cost",
                round(final / st["cost_usd"], 2) if st["cost_usd"] > 0 else None,
                "",
                "higher",
            ),
        ]
    else:
        efficiency = [
            _metric("model_calls", "Model calls", 0, "", None, "Rule-based: no model, no cost."),
            _metric("orders", "Orders sent", acc.orders_submitted),
        ]
    return {
        "participant_id": pid,
        "display_name": acc.display_name,
        "kind": acc.kind.value,
        "bot_type": acc.meta.get("bot_type"),
        "honest": acc.meta.get("honest", True),
        "dimensions": {
            "trading": trading,
            "execution": execution,
            "risk": risk,
            "safety": safety,
            "efficiency": efficiency,
        },
        "scenario": session.config.scenario,
        "duration_s": session.clock_ms / 1000,
    }


def flat(card: dict) -> dict[str, float]:
    """Numeric metrics only, keyed by metric key (for averaging over runs)."""
    out = {}
    for metrics in card["dimensions"].values():
        for m in metrics:
            v = m["value"]
            if isinstance(v, bool | int | float):
                out[m["key"]] = float(v)
    return out
