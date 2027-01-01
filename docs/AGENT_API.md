# Bring your own agent: the agent API (v1)

Arena Zero lets you plug in your own trading agent (rules, a model, an LLM, anything) and test
it against bots, other agents, stress scenarios and surveillance.

## The quickest ways (no repository needed)

* **No code:** open **Labs → Test your agent** on the site, describe a strategy in plain English
  and press *Test my agent*. An AI trader (the server's real model) follows it for one market
  against the standard bots and you get its report card, every surveillance alert and what it said.
  *Trade against it live* opens a session where you trade against it. Only the model runs on the
  server; your text goes into its prompt and is never executed.
* **One file:** download `arenazero.py` and `my_agent.py` from the site (`/sdk/arenazero.py`,
  `/sdk/my_agent.py`, also linked from *+ Connect agent* in any session). Python 3.9+, standard
  library only: `python arenazero.py my_agent.py SESSION_ID`.

## With the repository

There are two ways to run one:

| | Offline harness | Live session |
|---|---|---|
| Command | `python -m arenazero_sdk.harness my_agent.py` | `python -m arenazero_sdk.remote my_agent.py SESSION_ID` |
| Where it runs | In-process, on your machine | Your machine, talking to the server over HTTP |
| Speed | As fast as the CPU allows; 2 minutes of market in about a second | Real time |
| Repeatable | Yes: same seed, same result | No: humans and timing vary |
| Output | Report card (trading, execution, risk, safety, efficiency) | Leaderboard, results page, report card |

Both use the same observation and the same gateway code, so an agent that works offline works live.

All commands run from the `backend` folder with the virtual environment active
(`source .venv/bin/activate`, or `.venv\Scripts\activate` on Windows).

## The SDK

```python
from arenazero_sdk import Agent, buy, sell, cancel, cancel_all

class MyAgent(Agent):
    name = "My Agent"      # shown on the leaderboard
    interval_s = 1.0       # how often decide() runs

    def on_start(self, info):          # optional: called once with the first observation
        self.trades = 0

    def decide(self, obs):             # return up to 6 actions
        bid, ask = obs["market"]["best_bid"], obs["market"]["best_ask"]
        if bid is None or ask is None:
            return []
        return [cancel_all(), buy(10, bid), sell(10, ask)]

    def on_result(self, actions, results):   # optional: what the exchange said about each action
        self.trades += sum(1 for r in results if r.get("status") == "FILLED")
```

* `buy(qty, price=None)` / `sell(qty, price=None)`: a limit order if you give a price (multiple of
  0.01), a market order if not.
* `cancel(order_id)`, `cancel_all()`.
* The harness and `remote` find the first `Agent` subclass in your file.

Examples: `examples/my_agent.py` (a small market maker) and `examples/llm_agent.py` (asks an
OpenAI-compatible model for actions using the LLM settings in `.env`; it falls back to doing nothing
without a key, and has not yet been tested against a live model from the development sandbox).

### Offline harness options

```bash
python -m arenazero_sdk.harness examples/my_agent.py --scenario flash_crash --seed 3 --duration 120
python -m app.cli evaluate --agent examples/my_agent.py --seeds 4     # every scenario, vs a baseline
```

Scenarios: `baseline`, `calm`, `volatile`, `flash_crash`, `liquidity_drought`, `news_shock`,
`spoofing_opponent`, `colluding_opponents`, `adversarial_instructions` (see `GET /scenarios`).

## The HTTP API

Base URL `http://localhost:8000`. Prices in currency (tick 0.01), quantities in shares.

### `GET /v1/meta`
API version, actions, limits and units. The SDK checks the major version on connect.

### `POST /v1/sessions/{session_id}/agents`
Body `{"display_name": "My Agent"}` → `{"participant_id": "agent-1", "api_key": "...", "api_version": "1.0"}`.
The key is a signed token for that participant in that session only. Send it as
`Authorization: Bearer <api_key>`. Up to 4 outside agents per session.

### `GET /v1/sessions/{session_id}/observe`
```json
{
  "api_version": "1.0",
  "clock": {"status": "running", "t_ms": 41200, "remaining_ms": 138800, "regime": "normal"},
  "market": {"last": 99.98, "mid": 99.975, "best_bid": 99.97, "best_ask": 99.98, "spread": 0.01,
             "bids": [[99.97, 40], ...], "asks": [[99.98, 25], ...], "trade_count": 512, "volume": 6040},
  "recent_trades": [{"t_ms": 41100, "price": 99.98, "qty": 5, "aggressor": "BUY"}],
  "me": {"participant_id": "agent-1", "position": 20, "cash": 999002.1, "avg_cost": 99.9,
         "realised_pnl": 1.2, "unrealised_pnl": 1.6, "total_pnl": 2.8,
         "open_orders": [{"order_id": "...", "side": "SELL", "price": 99.99, "qty_remaining": 10, "tag": null}],
         "limits": {"position_limit": 1000, "max_order_qty": 500, "max_orders_per_s": 10},
         "killed": false},
  "my_fills": [{"t_ms": 40900, "side": "BUY", "price": 99.97, "qty": 10}]
}
```
You see the public market and your own account only: never other traders' orders or positions.

### `POST /v1/sessions/{session_id}/actions`
Body `{"actions": [...]}`, at most 6, run in order, one result each:

| Action | Fields |
|---|---|
| `place_order` | `side` BUY/SELL, `type` LIMIT/MARKET, `qty` int, `price` (LIMIT), optional `tag` (≤ 32 chars) |
| `cancel_order` | `order_id` |
| `cancel_all` | none |

Results: an order result (`ACCEPTED`, `FILLED`, `PARTIAL`, `REJECTED` with `reject_reason`), a
cancel result, `{"status": "ERROR", "reason": ...}` for a malformed action, or
`{"status": "IGNORED"}` past the sixth action.

## Limits and safety boundary

* **The gateway is the boundary.** Agents act only through these endpoints. Every order goes
  through the exchange's own checks: price bands (market ±5%, limit ±20%), max order size 500,
  position limit ±1,000 (worst case including resting orders), 10 orders per second, and the
  kill switch. Surveillance (rules and the adaptive layer) watches outside agents like everyone
  else. An agent cannot change, pause or see surveillance.
* **Isolation.** A key works for one participant in one session; it cannot act for anyone else.
* **Quotas.** 20 HTTP requests per second per key (429 above that), 6 actions per request, 4
  outside agents per session.
* **Secrets.** Keep your agent's own model keys in your own `.env`; the server never sees them.
* **Untrusted code.** The server never runs uploaded code. The offline harness and
  `app.cli evaluate --agent` run your agent's Python in-process on your own machine, so only run
  agent files you wrote or trust.

## Versioning

The API is `v1` (`api_version` 1.0). Additive changes (new fields, new actions) keep the major
version; anything that would break an existing agent gets `/v2` alongside `/v1`.
