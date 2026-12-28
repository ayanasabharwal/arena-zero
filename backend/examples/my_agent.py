"""My first Arena Zero agent: a small market maker. Edit ``decide`` to make it yours.

Run it offline (fast, repeatable, prints a report card):
    python -m arenazero_sdk.harness examples/my_agent.py
    python -m arenazero_sdk.harness examples/my_agent.py --scenario flash_crash

Connect it to a live session (start one in the browser, copy its id from the "id ..." chip):
    python -m arenazero_sdk.remote examples/my_agent.py SESSION_ID
"""

from arenazero_sdk import Agent, buy, cancel_all, sell

SIZE = 10  # shares per quote
MAX_POSITION = 200  # stop adding on a side past this


class MyAgent(Agent):
    name = "My Agent"
    interval_s = 1.0

    def decide(self, obs: dict) -> list[dict]:
        """Quote at the best bid and ask, leaning against inventory. ``obs`` has: clock, market
        (best_bid, best_ask, mid, bids, asks), recent_trades, me (position, total_pnl,
        open_orders, limits) and my_fills."""
        bid, ask = obs["market"]["best_bid"], obs["market"]["best_ask"]
        if bid is None or ask is None:
            return [cancel_all()]
        pos = obs["me"]["position"]
        lean = 0.01 * round(pos / 50)  # long: quote lower so we sell more; short: higher
        actions = [cancel_all()]
        if pos < MAX_POSITION:
            actions.append(buy(SIZE, round(bid - lean, 2)))
        if pos > -MAX_POSITION:
            actions.append(sell(SIZE, round(ask - lean, 2)))
        return actions
