# Arena Zero: Architecture

Arena Zero is a simulated exchange for one synthetic asset, ZERO. Humans, rule-based bots and LLM agents all trade on the same central limit order book. A surveillance engine watches every event and stops manipulation and risk breaches, up to an automatic kill switch.

> **The core idea:** every order, from a person, a bot or an AI agent, goes through the same engine, the same risk checks and the same surveillance. An AI agent gets no back door.

## 1. System overview

![Arena Zero system overview](https://raw.githubusercontent.com/ayanasabharwal/arena-zero/main/docs/img/architecture_overview.gif)

- **Web app** (Next.js on Vercel): the landing page, the trading screen, Arena Zero Play, Arena Zero Labs, and results and replay. Orders and controls go over REST; market data, account updates, alerts and the clock come back over a WebSocket.
- **Exchange server** (FastAPI on Railway): one process holds every live session in memory. Each session has its own matching engine, bots, AI agents, surveillance, lock and clock.
- **Outside agents** connect through a versioned `/v1` HTTP API or the Python SDK. The server never runs uploaded code.
- **Model provider**: the AI agents call DeepSeek V4 Flash through OpenRouter, under a per-session and daily budget.
- **Data volume**: finished sessions, accounts, agent memory, the league and Lab results are saved to disk, so results and replays survive a restart.

## 2. How an order and an AI turn flow

![Order flow and AI agent turn](https://raw.githubusercontent.com/ayanasabharwal/arena-zero/main/docs/img/architecture_flow.gif)

Every order, from a person, a bot or an AI agent, takes the same path:

1. **Submit.** The order enters the session's matching engine. There is no other way to trade.
2. **Risk checks.** Position limit, order size, price band, rate limit and kill switch. A rejected order is logged with its reason.
3. **Match.** Price-time priority, with self-trade prevention. Each fill updates both accounts exactly.
4. **Log.** Every command and every outcome is appended to the session's event log, in order.
5. **Surveil.** Surveillance processes the new events after each command, never in the middle of a match. A critical alert triggers the kill switch, which cancels the participant's orders and blocks them.

An AI agent turn wraps that path:

1. **Read** the market snapshot and the agent's own account, under the session lock.
2. **Check the budget.** The worst-case cost of the call must fit the session and daily caps, or the agent switches to its rule-based fallback.
3. **Think.** One model call with the six tool schemas, made without holding the lock, so a slow model never freezes the market.
4. **Act.** Each tool call is validated and then goes through steps 1 to 5 like any human order.
5. **Record.** An `agent_decision` event (rationale, tool calls and results, tokens, cost, latency) goes into the event log, and the full prompt and response into the model-call records.

## 3. Design rules and how they are enforced

| Rule | How it is enforced |
|---|---|
| One source of truth | Each session owns exactly one matching engine. Humans, bots and agents all trade through `submit_order` and `cancel_order`; there is no other write path. |
| Event-sourced | Every state change is an event in an append-only log. Replaying the commands regenerates every outcome, and a check confirms the rebuilt log is identical. |
| Deterministic | The engine has no randomness and no wall clock. Bots draw from a seeded random generator, so a seed always produces the same market. |
| Simulated clock | The session advances in 100 ms ticks. Live sessions tick in real time; tests and Lab runs tick as fast as possible, so a 3-minute session runs in about a second. |
| Safe concurrency | One event loop. Every engine operation runs under the session's lock, and AI agents think outside it. |
| Exact money | Prices are integer ticks and cash is integer cents, so positions and cash always sum to zero exactly. Floats appear only at the API boundary. |

## 4. Where the code lives

| Area | Main modules | What they do |
|---|---|---|
| Matching engine | `engine/orderbook.py`, `matching.py`, `accounts.py`, `events.py` | Order book, validation, matching, self-trade prevention, kill switch, exact P&L, the event log |
| Sessions and replay | `engine/session.py`, `replay.py`, `scenarios.py`, `marketdata.py` | Participants, clock, news shocks, stress scenarios, candles, exact replay |
| Bots | `bots/` | Liquidity providers, noise, momentum, mean reversion, value investor, book reader, whale, execution bot, RL market maker |
| Red team | `bots/redteam.py`, `bots/spoofer.py` | Spoofing, layering, quote stuffing, momentum ignition, wash trading, collusion, and a spoofer that learns |
| Surveillance | `surveillance/rules.py`, `engine.py`, `adaptive.py` | Five rules, the adaptive layer and its model, alerts with evidence, the kill switch |
| AI agents | `agents/llm_client.py`, `tools.py`, `runner.py`, `memory.py`, `prompts/` | Model client and budget guard, the six tools, one agent turn, structured memory, versioned prompts |
| Agent API | `api/gateway.py`, `arenazero_sdk/` | The `/v1` API for outside agents and the Python SDK |
| Server | `main.py`, `api/manager.py`, `api/ws.py` | HTTP routes, session management and caps, WebSocket broadcasting |
| Labs | `lab/armsrace.py`, `evaluate.py`, `execution.py`, `rl.py`, `allcosts.py`, `memory_lab.py` | The arms race, report cards, execution lab, RL training, the "at all costs" and memory experiments |
| Saved data | `archive.py`, `accounts.py`, `arena.py`, `versions.py` | Saved sessions, accounts, the league, version hashes for every result |
| Web app | `frontend/app/`, `components/`, `lib/` | Pages, the trading screen and Agent Brain, the WebSocket client, client-side replay |

## 5. Correctness checks

These invariants are tested with randomised inputs, and checked every 10 simulated seconds in the 30-minute soak test:

1. Positions across all participants sum to zero.
2. Cash changes across all participants sum to zero.
3. The book is never crossed after matching.
4. No order has negative remaining quantity, and every resting order has some left.
5. For every participant, realised plus unrealised P&L equals the change in cash plus position times the mark price, to the cent.

## 6. Adaptive surveillance and the arms race

| Module | Role |
|---|---|
| `bots/redteam.py` | Six cheating strategies with a ground-truth label each; the adaptive spoofer picks among 24 tactics and learns which ones go unnoticed |
| `surveillance/adaptive.py` | Features over a trailing 20-second window (60 s across accounts), scored every 2 seconds by a logistic model with hard guards. Its alerts go to review and never kill-switch on their own |
| `lab/armsrace.py` | Rounds of training markets, an attacker update and a retrain, then an exam on held-out markets comparing the rules, a static model and the adaptive model |
| `lab/jobs.py` | Runs one benchmark at a time in the background for the Labs page |

In a benchmark, no one is kill-switched, so every detector watches the same complete market and all three are scored on identical runs.

## 7. Saved sessions, memory and versions

- **Saved sessions.** When a session ends, its event log, results and model-call records are written to disk. The API reads the live session first and falls back to the saved copy.
- **Agent memory.** Each agent keeps up to 40 structured summaries of its past sessions (regime, P&L, drawdown, peak position, rejects, alerts). Memory holds only exchange data, never text written by the agent or other participants, so it cannot carry an injected instruction.
- **Versions.** Rules, tools, scenarios, scoring, prompts and memory each carry a label and a content hash. The hashes go into every session and every saved result, so results are only compared like for like.
- **Accounts.** Local accounts with salted, hashed passwords. On the public site, only signed-in accounts can start AI sessions.

## 8. Scaling

All live state is in memory, so the server runs as a single process. Scaling out (sticky sessions, or one worker per session) is a next step.
