# Deploying Arena Zero (Vercel + Railway)

The frontend (Next.js) goes on **Vercel**. The backend (FastAPI with WebSockets, a running market
clock and files on disk) goes on **Railway**, because it has to stay running. The model provider for
the public site is **OpenRouter** (the same DeepSeek V4 Flash model as HKUST). Keep your HKUST key for
your own laptop: it is personal and HKUST's platform is meant for university work and personal
learning.

## 1. GitHub

Create a repository (public, so judges can open it) and push this folder. `.env` is git-ignored and
never goes up. CI (`.github/workflows/ci.yml`) runs the backend tests and the frontend build on every
push.

## 2. OpenRouter key

Make an account at openrouter.ai and create an API key. Optional but cheap: a one-time credit purchase
of US$10 raises the free `:free` models from 50 to 1,000 requests a day, and the credit itself pays
for the non-free model when you want it.

## 3. Backend on Railway

1. New project → Deploy from GitHub repo → pick the repo. In the service settings set **Root
   Directory** to `backend`. Railway reads `backend/railway.json` (start command and health check).
2. **Volume:** add a volume mounted at `/app/data`. Saved sessions, accounts, memory and the league
   live there; without it they reset on every deploy.
3. **Networking:** generate a public domain, e.g. `arena-zero-production.up.railway.app`.
4. **Variables** (paste the API key yourself). With `PUBLIC_DEPLOYMENT=true` and no
   `SESSION_TOKEN_SECRET`, the server creates its own signing secret on the volume the first time it
   starts and reuses it after every restart.

| Variable | Value |
|---|---|
| `PUBLIC_DEPLOYMENT` | `true` |
| `ALLOWED_ORIGINS` | your Vercel URL, e.g. `https://arena-zero-exchange.vercel.app` |
| `REQUIRE_ACCOUNT_FOR_AI` | `true` (visitors must sign in before AI agents spend anything) |
| `LLM_PROVIDER` | `openai` |
| `LLM_BASE_URL` | `https://openrouter.ai/api/v1` |
| `LLM_AUTH_HEADER` | `bearer` |
| `LLM_API_KEY` | your OpenRouter key |
| `LLM_MODEL_FAST` | `deepseek/deepseek-v4-flash` |
| `LLM_MODEL_SMART` | `deepseek/deepseek-v4-flash` |
| `LLM_PRICE_IN` / `LLM_PRICE_OUT` | `0.065` / `0.18` |
| `LLM_MAX_OUTPUT_TOKENS` / `LLM_TIMEOUT_S` | `2000` / `45` |
| `LLM_SESSION_BUDGET_USD` / `LLM_DAILY_BUDGET_USD` | `0.10` / `1.00` |
| `MAX_CONCURRENT_SESSIONS` | `3` |

Check it: `https://<your-railway-domain>/health` should answer with `"status": "ok"` and `/config`
should show `"llm_ready": true`.

## 4. Frontend on Vercel

New project → import the same repo → **Root Directory** `frontend` (framework Next.js is detected).
Environment variables:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://<your-railway-domain>` |
| `NEXT_PUBLIC_WS_URL` | `wss://<your-railway-domain>` |

Deploy, then put the Vercel URL into Railway's `ALLOWED_ORIGINS` (step 3) and redeploy the backend.

## Costs

* Vercel's Hobby plan is free for personal, non-commercial projects.
* Railway's Hobby plan is US$5 a month and includes US$5 of usage across all your Railway projects,
  so if Quantfold is already on it, this backend shares that allowance. A small, mostly idle backend
  like this one usually fits inside it; check the usage page after a week.
* Model calls: about US$0.0004 per decision at the paid price, roughly US$0.02 for a full 3-minute
  session with both AI agents. The `:free` model costs nothing inside OpenRouter's daily limits. The
  daily budget cap stops all spending for the day once reached; the agents then use their rule-based
  fallback.

## What resets

The budget counters live in memory, so a restart resets them (the daily cap still applies from then
on). Everything in `/app/data` survives restarts and deploys if the volume is attached.
