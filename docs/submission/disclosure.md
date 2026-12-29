# Originality and resource disclosure

## What was built for this project

Everything in this repository except the third-party libraries listed below, all created for this
challenge after its registration opened on 20 October 2026: the matching engine, the event log and
replay, every bot and red-team bot, the surveillance rules, the adaptive layers and their model, the
AI agents and their prompts, the budget guard, the agent API and Python SDK, the Labs experiments,
the game layer, accounts, saved sessions and the web front end.

Design decisions are recorded in [`docs/DECISIONS.md`](../DECISIONS.md).

## Models and APIs used at run time

| What | Used for | Notes |
|---|---|---|
| OpenRouter, model DeepSeek V4 Flash (`deepseek/deepseek-v4-flash`) | The AI agents' decisions on the public site | Set through Railway environment variables. Capped at $0.10 per session and $1 per day. The key is never in the repo. |
| HKUST Generative AI API (OpenAI-compatible) | The AI agents' decisions in local development | Models are set in `.env` (`LLM_MODEL_FAST`, `LLM_MODEL_SMART`). The key is never in the repo. |
| Mock provider (built in) | Default; tests and the shipped Lab results | A fixed script, no network, no cost. |

No market data is used: every price comes from the simulation.

## Third-party libraries

Backend (Python): FastAPI (MIT), Uvicorn (BSD-3-Clause), Pydantic and pydantic-settings (MIT),
httpx (BSD-3-Clause), python-dotenv (BSD-3-Clause). Development: pytest (MIT), Hypothesis (MPL-2.0),
Ruff (MIT), Black (MIT).

Frontend (TypeScript): Next.js (MIT), React and React DOM (MIT), TradingView Lightweight Charts
(Apache-2.0; its attribution logo appears on the price chart), Tailwind CSS (MIT), PostCSS and
Autoprefixer (MIT), TypeScript (Apache-2.0), Fontsource Inter and Space Grotesk (SIL Open Font Licence). Development: ESLint (MIT), Prettier (MIT), Playwright
(Apache-2.0).

Versions: minimums in `backend/requirements*.txt`, exact pins in `frontend/package.json`.

## Licence

Arena Zero is released under the MIT licence (see `LICENSE`).
