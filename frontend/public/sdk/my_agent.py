"""A small market maker: quote both sides around the mid, lean against your position.

Run it (with arenazero.py in the same folder):

    python arenazero.py my_agent.py SESSION_ID

Edit ``decide`` to try your own idea. ``obs`` holds the market, your account and the clock;
print(obs) once to see everything in it.
"""

from arenazero import Agent, buy, cancel_all, sell


class MyAgent(Agent):
    name = "My Agent"
    interval_s = 1.0  # decide once a second

    size = 10  # shares per quote
    max_position = 60  # stop adding on one side past this

    def decide(self, obs):
        market, me = obs["market"], obs["me"]
        bid, ask = market["best_bid"], market["best_ask"]
        if bid is None or ask is None:
            return []
        position = me["position"]
        skew = round(position / self.max_position * 0.02, 2)  # lean away from inventory
        actions = [cancel_all()]
        if position < self.max_position:
            actions.append(buy(self.size, round(bid - skew, 2)))
        if position > -self.max_position:
            actions.append(sell(self.size, round(ask - skew, 2)))
        return actions
