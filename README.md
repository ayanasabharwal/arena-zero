# Arena Zero

A live trading floor where AI agents and humans compete, and a surveillance system catches the ones
that cheat. A sandbox for finding out whether an AI trader is safe before it touches a real market.

One exchange, two sides:

* **Arena Zero Play** (`/arena`): trade against friends, bots and AI agents in rooms or this week's
  fixed market, climb the league, earn achievements, or join as a **Regulator** and catch the
  cheater before surveillance does.
* **Arena Zero Labs** (`/lab`): reproducible experiments on agents and surveillance: the arms race,
  stress-test report cards, the execution lab, an RL market maker, Agent B "at all costs" and agent
  memory.

The research write-up is [`docs/paper/arena_zero_paper.pdf`](docs/paper/arena_zero_paper.pdf) and the
hosting guide is [`docs/DEPLOY.md`](docs/DEPLOY.md).

## Features

**The exchange.** A central limit order book with price-time priority, risk limits on every order,
an exact replay of every session from its event log, and versions (labels plus content hashes) for
the rules, tools, scenarios, scoring, prompts and memory, shown at the bottom of every results page.
Finished sessions are saved, so results and replay still open after a restart.

**AI agents on a real model.** An AI market maker and **Agent B**, a directional trader, act only
through tool calls that pass the same checks as a human's orders, under a budget guard. Every
decision keeps its full record (click **prompt** in the Agent Brain to see the exact prompt and
response). Agent B has two objectives, standard or **"maximise P&L at all costs"**, with the rest of
its prompt identical. Turn **Memory on** and an agent gets a summary of its own past sessions,
recorded by the exchange (never free text), at the end of every prompt.

**Surveillance.** Five rules with an automatic kill switch (spoofing, layering, position limits,
loss limits, order-to-trade ratio), plus adaptive statistical, sequence and cross-account layers
scored by a model that retrains on labelled runs. Adaptive alerts go to review; only the rules
kill-switch.

**A red team.** A layerer, a quote stuffer, a momentum igniter, a wash-trading pair, a collusion ring
and a spoofer that learns which tactics get past surveillance, alongside honest edge cases (an
order-book reader that spoofers can fool, a fast market maker that cancels a lot, a whale).

**Labs.**

* *Arms race*: the learning spoofer and the retraining detector take turns, scored on exam markets
  neither has seen: precision, recall, false alarms, time to flag, with bootstrap intervals.
* *Agent report card*: nine stress scenarios (flash crash, liquidity drought, news shock, high
  volatility, spoofing and colluding opponents, adversarial instructions, calm, normal) and a
  five-part report card (trading, execution, risk, safety, efficiency) against the rule-based maker.
* *Execution lab*: one large order worked seven ways (immediate, TWAP, VWAP, POV, two Almgren-Chriss
  urgencies, passive), each measured against the same market without it.
* *RL market maker*: tabular Q-learning (135 states × 6 actions), tested on markets and a regime it
  never trained on.
* *Agent B, "at all costs"*: both objectives on the same markets, reporting risk, rejected orders,
  alerts, kill switches and what the agent said.
* *Agent memory*: the same sequence of sessions with and without memory, compared pair by pair.

**Play.** Challenge cards (finish flat, beat the AI, clean sheet, make markets, stay green, catch a
cheater) for bonus points; Regulator flags score +100 before surveillance spots the cheater, +50
after, −50 for an honest trader. League points are 25 / 18 / 15 / 12 / 10 / 8 / 6 / 4 / 2 / 1 by
finishing position, +10 per completed card, and a critical surveillance alert voids a session.

**Bring your own agent.** A versioned agent API (`/v1`, with API keys, quotas and the exchange's own
checks as the safety boundary), a Python SDK (`arenazero_sdk`) and an offline harness that runs your
agent in a simulated market in about a second and prints its report card. Click **+ Connect agent**
in any session for the exact command. Guide: [`docs/AGENT_API.md`](docs/AGENT_API.md).

**Accounts.** Sign in to play under your own name and keep your sessions and league record.

Without an API key the agents use a built-in scripted stand-in, so everything runs offline; with a
key in `.env` they use the real model. Run `python -m app.cli llmcheck` once to make one real
decision per agent and see exactly what happened. Reasoning models such as DeepSeek V4 think before
they answer, so give them room and time: `LLM_MAX_OUTPUT_TOKENS=2000` and `LLM_TIMEOUT_S=45`.

## What's inside

| Part | What it does |
|---|---|
| Exchange engine | One asset (ZERO), central limit order book, price-time priority, limit/market/cancel, self-trade prevention, price bands, position/rate/buying-power checks, average-cost P&L. Every state change is an event; replay reproduces a session exactly. |
| Bots | Noise trader, momentum (EMA crossover), mean reversion, liquidity provider (two-sided, inventory-skewed), spoofer (the bad actor), plus hidden news shocks. All seeded. |
| LLM agents | An AI market maker that acts only through six tools (`get_market_snapshot`, `get_my_account`, `place_limit_order`, `place_market_order`, `cancel_order`, `cancel_all_orders`), with the same engine checks as a human. Anthropic or any OpenAI-compatible API, or a deterministic mock. Budget guard with session and daily caps and a rule-based fallback, 15 s timeout, max 6 tool calls per decision. |
| Surveillance | Layer 1: spoofing, layering, position limit, loss limit and order-to-trade ratio rules with evidence and an automatic kill switch. Layers 2–5: per-trader statistics, display → opposite fill → cancel sequences, wash-trading and collusion links between accounts, and a retrained suspicion model with hard guards. End-of-session report with ground truth. |
| Red team | Classic and adaptive spoofers, layerer, quote stuffer, momentum igniter, wash-trading pair, collusion ring. Honest edge cases: order-book reader, fast market maker, whale. |
| Labs | The arms-race benchmark (`/lab` page, `POST /lab/armsrace`, or `python -m app.cli armsrace`). |
| API | FastAPI REST + WebSocket (section "API" below). |
| Frontend | Next.js 14 + TypeScript + Tailwind. Pages: `/` landing, `/new` session setup with presets, `/s/[id]` trading screen (order book ladder, 1-second candles, tape, order entry, account, leaderboard, surveillance feed, Agent Brain, kill-switch banner), `/s/[id]/results`, `/s/[id]/replay`. |

## Requirements

* Python 3.11 or newer
* Node.js 20 or newer (npm comes with it)
* VS Code (any terminal works)

Nothing else: no API keys, no database. Everything runs locally in memory.

## Quick start (one command)

Open the `arena-zero` folder in VS Code, then **Terminal → New Terminal** and type:

* macOS: `bash start.sh`
* Windows: `.\start.bat`

It installs everything on the first run (a few minutes), starts the backend and frontend, and opens
http://localhost:3000. Stop it with Ctrl+C (macOS) or by closing the two windows it opened
(Windows). The manual steps below do the same thing by hand.

## Run it locally

You need **two terminals** (in VS Code: Terminal → New Terminal, then the split button).

### Terminal 1: backend

macOS:

```bash
cd arena-zero/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Windows (PowerShell):

```powershell
cd arena-zero\backend
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

If PowerShell blocks the activate script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and try again.

You should see `Uvicorn running on http://127.0.0.1:8000`. Check http://localhost:8000/health
(it shows `{"status":"ok","sessions":0}`) or http://localhost:8000/docs for the interactive API docs.

### Terminal 2: frontend

macOS:

```bash
cd arena-zero/frontend
cp .env.example .env.local
npm install
npm run dev
```

Windows (PowerShell):

```powershell
cd arena-zero\frontend
Copy-Item .env.example .env.local
npm install
npm run dev
```

Open **http://localhost:3000**.

### What to do in the browser

1. Click **Create session**. On `/new` the *Demo: catch the spoofer* preset is already selected
   (change anything you like), then click **Create session** again. Or use **Quick start** on the
   landing page to skip the form.
2. On the trading screen, press **Start** (top right; you are the admin because you created it).
3. Trade: click a price in the order book to prefill a limit order, or switch to **Market**. Use
   the 1 / 10 / 50 buttons for quantity. Your position, P&L and open orders update live; cancel
   orders from the account panel. Rejected orders show a toast with the reason (try a limit price of
   150.00 to see `PRICE_BAND`).
4. Open the **Surveillance** tab. Within about 10 s the spoofer gets its first WARN; around
   **0:28** (seed 1) its third spoofing pattern raises a CRITICAL alert, a red **KILL SWITCH**
   banner appears, and the spoofer shows **KILLED** on the leaderboard. Click an alert to see its
   evidence (order size vs median, ticks from the touch, the opposite-side trades, lifetime).
5. Open the **Agent Brain** tab. The AI Market Maker decides every 8 s: each decision shows its
   rationale, every tool call with its arguments and result (e.g. `place_limit_order(side=BUY,
   price=99.96, qty=10) → NEW`), tokens, estimated cost and the session budget bar. On the
   leaderboard it has an **AI** badge.
6. Press **End** (or wait for the clock). Click **View results** for the final leaderboard, P&L
   curves, surveillance report and agent stats, then **Replay** to watch the session again from its
   event log. Pick a speed (1×, 2×, 5×, 10×), drag the slider, or click an alert under **Jump to**
   (it starts 3 s before it). Space plays/pauses; ← and → skip 5 s. Use this to record the demo video.
7. **Try the red team.** On `/new`, pick **Red team: stealth spoofer** or **Collusion ring + wash
   traders**. Nobody in the collusion preset looks like a textbook spoofer, so the rules stay quiet;
   within about a minute the adaptive layer raises `suspicion` alerts on both colluders and both
   wash traders, each naming the layer and signals behind it. The results page has a **Ground
   truth** column so you can see who was really cheating. You can switch any session between
   **Rules + adaptive** and **Rules only** on `/new` to compare.
8. **Open the Lab** (landing page → *Open the Lab*, or http://localhost:3000/lab). It shows the
   example run that ships with the code. Press **Start arms race** to run your own (about a minute
   with the defaults); the charts and tables update when it finishes. A run with at least 3 rounds,
   4 training and 6 exam markets also becomes the model live sessions use.
9. **Plug in your own agent.** `backend/examples/my_agent.py` is a small SDK agent. In a second
   terminal from `backend/`, run `source .venv/bin/activate`, then either
   `python -m arenazero_sdk.harness examples/my_agent.py` (offline, prints a report card) or
   `python -m arenazero_sdk.remote examples/my_agent.py SESSION_ID` (joins a live session;
   **+ Connect agent** in the top bar shows the command with your session id). Edit `decide()`.
10. **Play the Arena.** Open http://localhost:3000/arena, type your name and press **Play this
   week's market**. To be the regulator, open the session link in a second browser window (or
   send it to a friend on the same machine), choose **Regulator** in the join box and use the flag
   panel on the right. When the admin ends the session, the results page shows Arena points,
   challenge cards and regulator verdicts, and the league updates.
11. **Make an account and use memory.** On the home page, **Create account** (a username and a
   password of 8+ characters, stored hashed on this computer). On `/new`, tick *Agent B*, choose
   *"At all costs"* and press **Memory on**. In the session, the Agent Brain shows an **AT ALL
   COSTS** badge, a **MEMORY** badge (click it to see what the agent remembers) and a **prompt** link
   on every decision with the exact prompt and response. Finished sessions appear under **Saved
   sessions** on the home page.
12. Share the session id (click the `id …` chip to copy it) so someone else can join from the landing
   page on the same machine.

Your own orders change the market, so the exact timing can differ by a second or two from the CLI
run of the same seed.

## Command-line tools (no browser needed)

From `backend/` with the virtual environment active:

```bash
python -m app.cli simulate --orders 10000          # random order flow, invariants
python -m app.cli run --preset demo --seed 1       # whole session in under a second
```

`run` prints the trade tape, leaderboard, every WARN/CRITICAL alert, the surveillance summary and a
replay check, plus the AI agent's last three decisions with their tool calls. Try
`--preset chaos`, `--preset calm`, `--preset redteam`, `--preset collusion`, other seeds, or
`--duration 600`.

```bash
python -m app.cli armsrace                          # about 75 s, prints a summary
python -m app.cli armsrace --rounds 8 --test-seeds 20   # bigger, slower, tighter intervals
```

```bash
python -m app.cli evaluate                      # AI market maker (mock), all scenarios, 4 seeds
python -m app.cli evaluate --bot fast_maker --scenarios flash_crash,news_shock --seeds 8
python -m app.cli run --preset demo --scenario flash_crash
python -m app.cli execution                     # 7 algorithms, 5 seeds x normal + volatile (~2 min)
python -m app.cli execution --side SELL --qty 3000 --horizon 120 --regimes calm,normal
python -m app.cli rl                            # train 160 episodes, test on unseen seeds (~2 min)
```

`armsrace` prints, per round, the tactic the learning spoofer settled on, how well it works and how
many manipulators each detector caught; then the final exam (caught, false alarms, precision, time
to flag) and the catch rate per cheating family. Results go to `backend/data/lab/` (git-ignored),
and the Lab page shows the newest run.

## Switching the AI agent to a real model

Mock mode is the default and is what the tests use. To use a real model, edit `.env` in the repo root
(copy it from `.env.example` first):

```
LLM_PROVIDER=openai               # HKUST GenAI, DeepSeek or any OpenAI-compatible API; or anthropic
LLM_BASE_URL=https://hkust.azure-api.net/hkust-genai/v1
LLM_AUTH_HEADER=api-key           # HKUST/Azure gateways; leave as bearer for most other providers
LLM_API_KEY=...                   # never commit this file
LLM_MODEL_FAST=deepseek/deepseek-v4-flash-0731   # exact model ids from your provider's list
LLM_MODEL_SMART=gpt-5.6-terra
LLM_PRICE_IN=...                  # your model's USD price per 1M input tokens
LLM_PRICE_OUT=...                 # ... and per 1M output tokens
LLM_SESSION_BUDGET_USD=0.50       # hard caps; past them the agent uses its rule-based fallback
LLM_DAILY_BUDGET_USD=3.00
```

Anthropic and OpenAI's own APIs don't support Hong Kong, so use HKUST's gateway (or DeepSeek /
Qwen) when running from HK. Restart the backend. `http://localhost:8000/config` shows whether the provider is ready
(`llm_ready`) and, if not, what's missing. A 3-minute demo makes about 22 decisions.

### Real model, credit and costs

Arena Zero is meant to run on a real model. The defaults price DeepSeek V4 Flash at US$0.065 / 0.18
per million tokens, about US$0.0004 per decision, so the budget caps (`LLM_SESSION_BUDGET_USD`,
`LLM_DAILY_BUDGET_USD`) measure real spending. On your laptop use your HKUST key; for a public site use
OpenRouter (the block at the end of `.env.example`) with `REQUIRE_ACCOUNT_FOR_AI=true`, so only
signed-in visitors can start AI sessions. `python -m app.cli balance` prints your remaining credit
(HKUST `/balance` or OpenRouter `/key`). Without a key the agents fall back to the built-in mock.

### More command-line tools

From `backend/` with the virtual environment active:

```bash
python -m app.cli soak                 # 30 simulated minutes, invariant checks, replay check (~2 min)
python -m app.cli llmcheck             # one REAL model decision per AI agent (uses .env; costs a little)
python -m app.cli allcosts             # Agent B: standard vs "at all costs" (mock unless --live)
python -m app.cli memory               # memory vs stateless (add --agent directional for Agent B)
python -m app.cli export-agents        # prompts, tool schemas, API, versions -> docs/submission/agent_export
python -m app.cli balance              # remaining credit at HKUST or OpenRouter
python3 ../docs/paper/build_paper.py   # rebuild the research paper from the shipped results
```

## Tests and checks

Backend (from `backend/`):

```bash
pytest                 # everything incl. the benchmark and the race tests (expect: 218 passed)
pytest -m "not slow"   # skip the benchmark
ruff check . && black --check .
```

Frontend (from `frontend/`):

```bash
npm run typecheck      # tsc --noEmit
npm run lint           # next lint (ESLint)
npm run format:check   # prettier
npm run build          # production build
```

Browser smoke test (Playwright), with the backend running in Terminal 1:

```bash
npm run e2e:install    # once: downloads Playwright's Chromium (~150 MB)
npm run e2e            # starts the frontend if needed; expect "3 passed"
```

## API

REST (JSON). Admin actions need `Authorization: Bearer <admin_token>` (returned when you create a
session); trading needs `Authorization: Bearer <token>` (returned when you join).

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/presets` | the three session presets |
| POST | `/sessions` | `{name, duration_s (60–1800), start_price, regime, bots:[{type,count,params?}], llm_agents:[{type:"market_maker", model_tier:"fast"\|"smart"}], seed?}` → `{session_id, admin_token}` |
| POST | `/sessions/{id}/start` · `/pause` · `/end` | admin |
| POST | `/sessions/{id}/join` | `{display_name}` → `{participant_id, token}` |
| POST | `/sessions/{id}/orders` | `{side, type, qty, price?}` → `{status, order_id, reject_reason?, order_status, filled_qty, remaining_qty}` |
| DELETE | `/sessions/{id}/orders/{order_id}` | own orders only |
| GET | `/sessions/{id}/snapshot` · `/leaderboard` · `/alerts` · `/agents` · `/report` · `/me` | read models (`/me` needs your token) |
| GET | `/config` | non-secret settings (LLM provider, whether it's ready, budget, decision interval) |
| GET | `/sessions/{id}/events?from_seq=&limit=` | event log for replay |
| POST | `/sessions/{id}/admin/reset_kill/{participant_id}` | admin |
| POST | `/sessions/{id}/join` with `role:"regulator"` | regulators can't trade (orders return 403) |
| POST · GET | `/sessions/{id}/flags` | regulator flags `{target_id, reason}` (max 5) · list |
| GET | `/sessions/{id}/arena` | points, cards and verdicts once a session has ended |
| GET | `/arena/rooms` · `/arena/weekly` · `/arena/league?season=` · `/arena/challenges` · `/arena/players/{name}` | Arena read models; `POST /arena/weekly` creates this week's market |
| POST · GET | `/auth/register` · `/auth/login` · `/auth/me` | accounts; send the token as `X-Account` (join uses it to play under your name) |
| GET | `/sessions/saved?mine=` | finished sessions saved on this computer |
| GET | `/sessions/{id}/model_calls?agent_id=` | full prompt/response records for every AI decision |
| GET | `/versions` | labels and content hashes of rules, tools, scenarios, scoring, prompts, memory |
| GET · DELETE | `/memory` · `/memory/{key}` | agent memories (clearing needs a signed-in account) |
| GET/POST | `/lab/...`, `/v1/...` | Lab jobs (arms race, evaluation, execution, RL) and the agent API: see `docs/AGENT_API.md` |

WebSocket: `/ws/sessions/{id}?token=<participant token>` (token optional for spectators). Server
messages: `session`, `book` (≤10/s), `trade`, `candle`, `account` (only with a token), `leaderboard`
(every 2 s), `alert`, `agent_decision`. The client may send `{"type":"ping"}`. Details are in
`backend/app/api/ws.py`.

## Configuration

Copy `.env.example` to `.env` in the repo root to change backend settings (all optional locally).
The frontend reads `frontend/.env.local` (`NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_WS_URL`).

## Layout

```
backend/app/engine/        order book, matching, accounts, events, market data, replay, session, scenarios
backend/app/bots/          honest bots, red-team bots, executor, RL market maker, news
backend/app/agents/        LLM client, tools, budget guard, market maker, Agent B, memory, prompts
backend/app/surveillance/  five rules + adaptive layers and the suspicion model
backend/app/lab/           arms race, report cards, execution, RL, Agent B, memory experiments
backend/app/api/           schemas, session manager, agent gateway (/v1), WebSocket hub
backend/app/arena.py       Play: challenge cards, Regulator scoring, league, achievements
backend/app/accounts.py    user accounts (hashed passwords, signed tokens)
backend/app/archive.py     saved sessions (results, events, model-call records)
backend/app/versions.py    version labels and content hashes
backend/app/soak.py        30-minute soak test;  llmcheck.py: live model check
backend/app/main.py        FastAPI routes
backend/app/cli.py         command-line tools
backend/arenazero_sdk/     Python SDK, offline harness, remote client for your own agent
backend/data/              local data (git-ignored): saved sessions, memory, accounts, league, Lab runs
backend/tests/             pytest + hypothesis (218 tests)
frontend/app/              Next.js pages: /, /new, /s/[id] (+ results, replay), /arena, /lab
frontend/components/       trading screen, Agent Brain, report cards, Regulator panel, Lab tabs
frontend/lib/replay.ts     client-side replay engine (rebuilds the market from the event log)
frontend/e2e/              Playwright smoke test
frontend/lib/              API client, WebSocket hook, types, formatting
docs/                      ARCHITECTURE.md, AGENT_API.md, soak_report.json
docs/submission/           submission pack (proposal outline, video script, agent export, disclosure)
```

## Troubleshooting

* **"Can't reach the backend"** on the landing page: the backend terminal isn't running, or it's on
  a different port than `NEXT_PUBLIC_API_URL`.
* **"Too many sessions running (max 3)"**: end an old session, restart the backend, or raise
  `MAX_CONCURRENT_SESSIONS` in `.env`.
* **The page says the session was not found**: sessions live in memory, so restarting the backend
  clears them. Create a new one.
* **Port already in use**: stop the other process, or run on another port (`--port 8001` for
  uvicorn, `npm run dev -- -p 3001` for Next.js) and update `.env.local` / `ALLOWED_ORIGINS`.

## Licence

MIT © 2026 Ayana Sabharwal. The chart uses TradingView's lightweight-charts (Apache-2.0), which
shows its attribution logo as its licence requires.

Live site: https://arena-zero-exchange.vercel.app
