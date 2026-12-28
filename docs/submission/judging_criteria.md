# Against the judging criteria

Evidence is what is built and measured in this repo. Context on the regulatory interest in agentic
trading and surveillance is in the project overview PDF.

| Criterion (points) | What Arena Zero shows | Evidence |
|---|---|---|
| Technical Innovation & Safety (30) | AI agents act only through tool calls on a real matching engine, with the same risk checks as humans, a budget guard and a full record of every prompt and response. Surveillance has five rules with an exchange-enforced kill switch plus adaptive statistical, sequence and cross-account layers. A learning attacker vs a retraining detector, scored on held-out markets. Agent B "at all costs" and an agent-memory experiment. | Spoofer kill-switched in 10/10 demo seeds with 0 critical alerts on honest traders; adaptive recall 0.50 vs 0.21 for the rules; 218 backend tests including concurrency races, 3 browser tests; 30-minute soak with 0 invariant violations and an identical replay; versioned rules, tools, scenarios, scoring and prompts. |
| Functionality & UX (25) | Trading screen (order book, candles, tape, click-to-trade, account, leaderboard, surveillance feed, Agent Brain), results with report cards, exact replay, Play (rooms, weekly market, league, Regulator mode, challenge cards), Labs (six experiments), accounts and saved sessions. | Screenshots from the running app; 3 browser tests; saved sessions open and replay after a restart. |
| Application Scenario Fit (25) | Finance and business: testing whether trading agents are safe before they touch real markets, and market surveillance. | Labs reports: stress-test report cards, execution costs, Agent B, memory. |
| Business Value & Social Impact (20) | Education (students and trading clubs learn market microstructure and manipulation by playing), a safety sandbox for teams building trading agents (bring your own agent through the API and SDK), a path to agent competitions. | Agent API and SDK with an offline harness; weekly league. User testing has not been done yet; see `user_testing.md`. |
