"""The end-of-round explanation for one player: profit, rank, best and worst trade, who cheated and
how, and one tip. Built from the session's event log once the round is over."""

from __future__ import annotations

from collections import deque

from app.engine.events import EventType
from app.engine.session import Session

WATCH = (
    "Watch for big orders a few ticks from the price that vanish before anyone trades with them."
)

HOW = {
    "spoofing": "placed big orders it never meant to fill to push the price, traded small on "
    "the other side, then cancelled the big orders",
    "adaptive_spoofing": "kept changing the size and distance of its fake orders to slip past "
    "surveillance",
    "layering": "stacked several fake orders at different prices on one side to fake pressure",
    "wash_trading": "traded with a partner account to fake volume without any real change of owner",
    "quote_stuffing": "flooded the book with orders it cancelled straight away",
    "collusion": "worked with other accounts to move the price together",
    "momentum_ignition": "fired bursts of aggressive orders to start a price run, then traded "
    "into it",
}


def _trips(session: Session, pid: str) -> tuple[list[dict], int]:
    """FIFO round trips for ``pid`` (closed pieces, in dollars) and its final position."""
    lots: deque[list] = deque()  # [signed qty, price_ticks, ts_ms]
    trips: list[dict] = []
    for ev in session.engine.log.since(0):
        if ev.type is not EventType.TRADE:
            continue
        p = ev.payload
        if pid not in (p["buyer_id"], p["seller_id"]):
            continue
        signed = p["qty"] if p["buyer_id"] == pid else -p["qty"]
        price, ts = p["price_ticks"], p["ts_ms"]
        while signed and lots and (lots[0][0] > 0) != (signed > 0):
            lot = lots[0]
            m = min(abs(signed), abs(lot[0]))
            long = lot[0] > 0
            pnl_ticks = (price - lot[1]) * m if long else (lot[1] - price) * m
            trips.append(
                {
                    "side": "long" if long else "short",
                    "qty": m,
                    "entry": lot[1] / 100,
                    "exit": price / 100,
                    "opened_s": round(lot[2] / 1000, 1),
                    "closed_s": round(ts / 1000, 1),
                    "pnl": round(float(pnl_ticks) / 100, 2),
                    "open": False,
                }
            )
            lot[0] += m if lot[0] < 0 else -m
            signed += m if signed < 0 else -m
            if lot[0] == 0:
                lots.popleft()
        if signed:
            lots.append([signed, price, ts])
    raw_mark = session.engine.mark_price()
    mark = None if raw_mark is None else float(raw_mark)
    position = sum(lot[0] for lot in lots)
    if mark is not None:
        for lot in lots:
            long = lot[0] > 0
            q = abs(lot[0])
            pnl_ticks = (mark - lot[1]) * q if long else (lot[1] - mark) * q
            trips.append(
                {
                    "side": "long" if long else "short",
                    "qty": q,
                    "entry": lot[1] / 100,
                    "exit": round(mark / 100, 4),
                    "opened_s": round(lot[2] / 1000, 1),
                    "closed_s": None,
                    "pnl": round(float(pnl_ticks) / 100, 2),
                    "open": True,
                }
            )
    return trips, position


def _cheaters(session: Session) -> list[dict]:
    aliases = getattr(getattr(session, "_public_mask", None), "names", {}) or {}
    out = []
    for acc in session.engine.accounts.values():
        if acc.meta.get("hidden") or acc.meta.get("honest", True) is not False:
            continue
        mine = [a for a in session.surveillance.alerts if a.participant_id == acc.participant_id]
        warn = [a for a in mine if a.severity.value != "INFO"]
        kill = next((a for a in mine if a.kill_switch), None)
        attack = acc.meta.get("attack") or acc.meta.get("bot_type") or "cheating"
        out.append(
            {
                "name": acc.display_name,
                "alias": aliases.get(acc.display_name),
                "attack": attack,
                "how": HOW.get(attack, "broke the market's rules"),
                "first_alert_s": round(warn[0].ts_ms / 1000, 1) if warn else None,
                "killed_s": round(kill.ts_ms / 1000, 1) if kill else None,
                "example": warn[0].explanation if warn else None,
            }
        )
    return out


def _tip(me: dict, trips: list[dict], market_orders: int, limit_orders: int) -> str:
    if me["fills"] == 0:
        return (
            "You didn't trade. Click a green price in the order book, then the green button, to "
            "place your first buy."
        )
    if abs(me["position"]) > 20:
        return (
            f"You finished holding {me['position']:+d} shares, so the last price move decided your "
            "result. Sell back (or buy back) before the clock runs out."
        )
    if market_orders > limit_orders:
        return (
            "Most of your orders were market orders, which pay the spread. Place limit orders at "
            "a green or red price and let others trade with you to earn it instead."
        )
    if me["pnl"] < 0:
        worst = min(trips, key=lambda t: t["pnl"]) if trips else None
        if worst and worst["pnl"] < 0:
            return (
                "Cut losing positions sooner: your worst trade lost "
                f"{abs(worst['pnl']):.2f}. Set a point where you'll admit you're wrong."
            )
        return (
            "Quote a little further from the price when it's moving fast, so you don't get run "
            "over."
        )
    return (
        "Good round. Next time try beating the AI market maker, and stay within 20 shares of flat."
    )


def player_summary(session: Session, pid: str) -> dict:
    """The explanation card for one human participant."""
    acc = session.engine.accounts[pid]
    board = session.leaderboard()
    traders = [
        r
        for r in board
        if session.engine.accounts[r["participant_id"]].meta.get("role") != "regulator"
    ]
    row = next(r for r in board if r["participant_id"] == pid)
    rank = next((i for i, r in enumerate(traders, 1) if r["participant_id"] == pid), None)
    trips, _ = _trips(session, pid)
    market_orders = limit_orders = 0
    for ev in session.engine.log.since(0):
        if ev.type is EventType.ORDER_ACCEPTED and ev.payload.get("participant_id") == pid:
            if str(ev.payload.get("type") or ev.payload.get("order_type")).upper() == "MARKET":
                market_orders += 1
            else:
                limit_orders += 1
    me = {
        "name": acc.display_name,
        "role": acc.meta.get("role") or "trader",
        "pnl": row["total_pnl"],
        "rank": rank,
        "of": len(traders),
        "position": row["position"],
        "fills": row["fills"],
    }
    best = max(trips, key=lambda t: t["pnl"]) if trips else None
    worst = min(trips, key=lambda t: t["pnl"]) if trips else None
    if best is worst:
        worst = None
    cheaters = _cheaters(session)
    flags = []
    if me["role"] == "regulator":
        from app.arena import score_flag

        flags = [score_flag(session, f) for f in session.flags if f["by"] == pid]
    if me["role"] == "regulator":
        if any(f["points"] == 100 for f in flags):
            tip = "Perfect: you flagged the cheater before the computer did."
        elif any(f["points"] == 50 for f in flags):
            tip = "You caught them. Flag before surveillance's first alert next time for +100."
        elif any(f["points"] < 0 for f in flags):
            tip = "That trader was honest. " + WATCH
        else:
            tip = WATCH
    else:
        tip = _tip(me, trips, market_orders, limit_orders)
    return {
        "me": me,
        "best_trade": best,
        "worst_trade": worst,
        "trades": len(trips),
        "market_orders": market_orders,
        "limit_orders": limit_orders,
        "cheaters": cheaters,
        "flags": flags,
        "tip": tip,
    }


def summaries(session: Session) -> dict[str, dict]:
    """One summary per human participant (computed when the round ends)."""
    return {
        a.participant_id: player_summary(session, a.participant_id)
        for a in session.engine.accounts.values()
        if a.kind.value == "human"
    }
