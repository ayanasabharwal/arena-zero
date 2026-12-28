# Arena Zero: Architecture

Arena Zero is a simulated exchange for one synthetic asset (ZERO). Humans, rule-based bots and
LLM agents all trade on the same central limit order book. A surveillance engine watches the
event stream and polices manipulation and risk breaches, up to an automatic kill switch.

## 1. System overview

```
┌──────────────────────────────┐      REST (orders, control)      ┌───────────────────────────────────────────┐
│ Next.js 14 frontend (Vercel) │ ───────────────────────────────▶ │ FastAPI backend (Railway, 1 worker)       │
│  /        landing            │ ◀─────────────────────────────── │                                           │
│  /s/[id]  trading screen     │      WebSocket (market data,     │  SessionManager                           │
│  /new /arena /lab /results   │      account, alerts, clock)     │   └─ Session (one per game)               │
└──────────────────────────────┘                                  │       ├─ MatchingEngine  (sync, atomic)   │
                                                                  │       │    ├─ OrderBook (int ticks)       │
                                                                  │       │    ├─ Accounts (avg-cost P&L)     │
                                                                  │       │    └─ EventLog (append-only)      │
                                                                  │       ├─ MarketData (1 s candles, volume) │
                                                                  │       ├─ Bots (seeded RNG)                │
                                                                  │       ├─ LLM agents (budget-capped)       │
                                                                  │       └─ SurveillanceEngine (consumes log)│
                                                                  │  SessionRunner (asyncio task per session) │
                                                                  │  WsManager (broadcast per session)        │
                                                                  └───────────────┬───────────────────────────┘
                                                                                  │ when a session ends
                                                                                  ▼
                                                                  data/ on a volume (saved sessions, accounts,
                                                                  agent memory, league, Lab results)
```

## 2. Design rules (from the spec, and how they are enforced)

| Rule | How it is enforced |
|---|---|
| Single source of truth | Each `Session` owns exactly one `MatchingEngine`. Humans (REST), bots and agents all call `engine.submit_order()` / `engine.cancel_order()`. There is no other write path. |
| Event-sourced | Every state change appends an `Event(seq, ts_ms, type, payload)` to the session's `EventLog`. Command events (`participant_joined`, `order_submitted`, `cancel_requested`, `kill_switch`, `kill_reset`, `session_state`) are enough to rebuild everything; outcome events (`order_accepted`, `order_rejected`, `trade`, `order_cancelled`) are regenerated on replay and checked for equality. |
| Deterministic engine | The engine has no randomness and no wall clock. Time comes in as `ts_ms` from the session clock. Bots own the randomness through a seeded `random.Random`. |
| The clock | `Session.step()` advances simulated time by `tick_ms` (default 100) and runs every bot. Live sessions call `step()` from an asyncio task every 100 ms of wall time; the CLI and tests call it in a tight loop, so a 3-minute session runs in about a second. |
| Concurrency | One asyncio loop. Every engine operation for a session runs under that session's `asyncio.Lock`. No threads touch the engine. |

## 3. Event flow for one order

```
participant ──submit_order──▶ MatchingEngine
                                 1. append order_submitted (the command)
                                 2. validate → order_rejected(reason) and stop, or
                                 3. append order_accepted
                                 4. match against opposite side (price-time priority)
                                      ├─ self-trade? cancel the resting order (order_cancelled STP)
                                      └─ each fill → apply to both accounts, append trade
                                 5. LIMIT remainder rests; MARKET remainder → order_cancelled
Session ─after every command──▶ SurveillanceEngine.process_new_events()
                                 → alert_raised events
                                 → CRITICAL kill rule → engine.kill_switch(pid) → kill_switch + order_cancelled
WsManager ─after every tick───▶ reads events since last broadcast → book / trade / candle / account / alert ...
```

An LLM agent turn is: (1) under the session lock, read the market snapshot and own account;
(2) without the lock, call the model with those results and the six tool schemas; (3) under the lock,
validate each returned tool call and execute it through the same `Session.submit` / `cancel` path as
a human, then log one `agent_decision` event. The budget guard is checked before step 2.

Surveillance runs *between* commands, never inside one, so a kill switch can't interrupt a match
that is in progress.

## 4. Module map

```
backend/app/
  config.py                Settings from env (pydantic-settings)
  engine/models.py         Side, OrderType, OrderStatus, RejectReason, ParticipantKind, Order, Trade
  engine/orderbook.py      Price levels (sorted int prices) + FIFO deques, top-N depth, order index
  engine/accounts.py       Account: cash (int cents), position, exact avg-cost (Fraction), realised/unrealised P&L
  engine/events.py         Event, EventLog (append-only, listeners, from_seq reads)
  engine/matching.py       MatchingEngine: validation, matching, STP, cancel, kill switch, rate limiting
  engine/marketdata.py     1-second OHLC candles and volume, derived from trade events
  engine/replay.py         Rebuild an engine from an event log and check that it reproduces the log
  engine/session.py        Session: config, participants, clock, bots, news shocks, surveillance wiring, leaderboard
  bots/                    base, noise, momentum, meanrev, liquidity, spoofer, news (hidden)
  cli.py                   `python -m app.cli simulate`  and `python -m app.cli run` 
  agents/llm_client.py     AgentConfig, LLMClient (mock / Anthropic / OpenAI over httpx), BudgetGuard
  agents/tools.py          The six tool schemas, argument models and executors (all via Session/engine)
  agents/base.py           LLMAgent: prompt, decision timing, budget check, fallback, history, stats
  agents/market_maker_agent.py  Agent A: scripted (mock) and fallback quoting policies
  agents/runner.py         One turn: read context under the lock, call the model outside it, act under it
  agents/prompts/          Versioned system prompts (market_maker_v1.md)
  surveillance/rules.py    Rule parameters, alert records and per-order tracking state
  surveillance/engine.py   The five detectors: consumes events, raises alerts, kill switch, report
  api/schemas.py           Request/response models
  api/ws.py                WebSocket hub: per-session clients, batched messages (protocol in docstring)
  api/manager.py           SessionManager: create/join/run sessions, tokens, concurrency caps, janitor
  main.py                  FastAPI routes
frontend/
  app/page.tsx             Landing: pitch, explainer, Create session / Quick start demo, join by id
  app/new/page.tsx         Session setup: presets, duration, regime, bots, AI agents, seed, price
  app/s/[id]/page.tsx      Trading screen
  app/s/[id]/results/      Final leaderboard, P&L curves, surveillance report, agent stats
  app/s/[id]/replay/       Same layout as trading, driven by lib/replay.ts over the event log
  e2e/                     Playwright smoke test
  components/              OrderBook, PriceChart, PnlChart, TradeTape, OrderEntry, AccountPanel,
                           Leaderboard, AlertsFeed, AgentBrain, TopBar, KillBanner, Toasts
  lib/                     api.ts (REST), useSessionStream.ts (WebSocket + reducer), replay.ts,
                           createSession.ts, types, format
```

## 5. Units and money

* Prices are **integer ticks** (tick = 0.01). 100.00 = 10000 ticks. No floats in matching.
* Cash is **integer cents**: a fill of `qty` at `price_ticks` moves exactly `qty * price_ticks` cents.
  Because tick = 0.01 = 1 cent, cash stays an exact integer, so the cash-sum invariant is exact.
* Average cost is tracked as an exact `Fraction` of ticks, so realised + unrealised P&L always equals
  `cash − starting_cash + position × mark` to the cent. Floats appear only at the API boundary.

## 6. Invariants (tested with hypothesis)

1. Σ position over all participants = 0
2. Σ (cash − starting cash) over all participants = 0 (no fees)
3. The book is never crossed after matching (best bid < best ask)
4. No order has negative remaining quantity, and every resting order has remaining > 0
5. Per participant: realised + unrealised = cash change + position × mark (exact)

## 7. Adaptive surveillance and the arms race

Modules:

| Module | Role |
|---|---|
| `app/bots/honest_extra.py` | Order-book reader (trades with depth imbalance), fast market maker, whale |
| `app/bots/redteam.py` | Adaptive spoofer (24 tactics: size × split × distance × hold, plus a no-fake baseline), layerer, quote stuffer, momentum igniter, wash pair, collusion ring. Each has a ground-truth `attack` label. Pairs share a per-session `channel` via the `team` parameter. |
| `app/surveillance/adaptive.py` | Event-driven features over a trailing 20 s window (60 s for cross-account), evaluated every 2 s; logistic suspicion model with hard guards; graded WARN / CRITICAL-for-review alerts raised through the rule engine so they share the feed, report and event log |
| `app/lab/armsrace.py` | The benchmark loop: train markets (one tactic each) → attacker update (UCB picks, softmax policy) → exam on fixed held-out seeds (rules vs static vs adaptive) → retrain. Also scoring (precision/recall/FPR, time to flag, deceived fills, bootstrap CIs) |
| `app/lab/jobs.py` | One background benchmark at a time, polled by the UI |
| `frontend/app/lab/page.tsx` | Run panel, headline numbers, round-by-round charts, final exam, per-family table, attacker's notebook, misses, model card |

In benchmark mode a session runs with `enforce=False`: nobody is kill-switched and every detector
watches the same complete run, so all three are scored on identical markets.

## 8. Scaling note

State is in memory per session, so the backend runs a single Uvicorn worker. Horizontal scaling
(sticky sessions or moving the engine into a dedicated worker per session) is a v2 item.

## 8. Saved sessions, Agent B and memory

```
            ┌──────────── Session ─────────────┐
 .env ──► LLMClient ◄── LLMAgent (market maker | Agent B)
            │          │   ▲ memory block (structured, from MemoryStore)
            │          ▼
            │   tool calls ─► risk checks ─► MatchingEngine ─► EventLog ─► replay
            │          │                                   └─► surveillance
            └─► model-call records (prompt, response, tools, tokens, latency)
 on end ─► archive.save  (data/sessions/<id>: read models, events, model calls)
        ─► MemoryStore.append (data/memory/<key>.json)   ─► arena.record (league)
```

* `app/versions.py` hashes the definitions and source behind rules, tools, scenarios, scoring,
  prompts and memory; the hashes go into every session's first event and every saved result.
* `app/archive.py` writes finished sessions to disk; API read endpoints fall back to it when a
  session is no longer in memory (after a restart).
* `app/accounts.py` holds local accounts; joining with an `X-Account` token plays under that name.
* `app/agents/memory.py` keeps up to 40 structured entries per agent, builds the prompt block, and
  chooses a trading style for the scripted policies.
* `app/lab/allcosts.py` and `app/lab/memory_lab.py` are the two new Lab experiments; `app/soak.py` and
  `app/llmcheck.py` are the soak test and the live model check.
