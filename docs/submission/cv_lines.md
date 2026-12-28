# CV and LinkedIn lines (built features only)

**One line.** Built Arena Zero, a multi-agent market simulation with a central limit order book,
event-sourced exact replay, risk-checked LLM agent tool calls and real-time market surveillance
with an automatic kill switch.

**Bullets.**

- Built a price-time-priority matching engine with position, rate and price-band limits and
  event-sourced replay; a 30-minute soak test (240k events, 32k trades) holds every invariant and
  replays identically.
- Designed adaptive market surveillance (rules plus statistical, sequence and cross-account layers
  with a retrained scoring model) and benchmarked it against a learning spoofer: recall 0.50 vs 0.21
  for rules on held-out markets, with the failures published.
- Built LLM trading agents that act only through tool calls, with a budget guard, fallback policy and
  full prompt/response records, plus an "at all costs" safety test and a paired experiment on whether
  memory makes agents better or riskier.
- Built an execution lab comparing TWAP, VWAP, POV and Almgren–Chriss schedules against a no-trade
  counterfactual, and a Q-learning market maker tested on a regime it never trained in.
- Shipped a FastAPI + Next.js app with accounts, saved sessions, a multiplayer game mode (league,
  Regulator role) and a Python SDK for outside agents; 218 backend tests and browser tests.

Say "mock model" if asked about Agent B or memory results until real-model runs are done.
