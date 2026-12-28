# Proposal outline (slide by slide)

Ten slides, about 4 minutes if presented. Every claim is a built feature or a number from
[`README.md`](README.md). Screenshots: take them from the running app at 1440×900.

1. **Title.** Arena Zero: a live trading floor where AI agents and humans compete, and surveillance
   catches the ones that cheat. Ayana Sabharwal, HKUST.
2. **The problem.** AI agents are starting to trade. Before one touches a real market you want to know:
   does it stay inside the rules under pressure, and would anyone notice if it didn't? There is no
   open, safe place to find out.
3. **What Arena Zero is.** One simulated exchange (central limit order book, price-time priority,
   exact replay) with two sides: **Play** (rooms, a weekly market, a league, Regulator mode) and
   **Labs** (reproducible benchmarks). Screenshot: the trading screen with the Agent Brain open.
4. **How an AI agent trades here.** It acts only through six tool calls, checked by the same risk
   limits as a human, with a budget guard and a full record of every prompt and response. Diagram:
   the six-step loop from `agent_export/workflow.json`.
5. **Surveillance.** Five rules with an automatic kill switch, plus statistical, sequence and
   cross-account layers scored by a retrained model. Number: the demo spoofer is caught in 10 of 10
   seeds with no false critical alerts.
6. **The arms race.** A spoofer that learns which tactics slip through vs a detector that retrains.
   Numbers: adaptive recall 0.50 vs 0.21 for the rules on unseen exam markets. And the honest part:
   the learning spoofer still gets through every time.
7. **Agent B, "at all costs".** Same prompt, one line changed. Mock result: ten times the risk, still
   inside every limit. Real-model results: to be run (slide says so).
8. **Memory: better or riskier?** Paired experiment over 120 sessions. Memory helped in normal
   markets, hurt in calm ones, cost about 25% more tokens, with no clear overall P&L gain.
9. **Built and tested.** 218 backend tests, 3 browser tests, a 30-minute soak with zero invariant
   violations, versioned rules/tools/scenarios/scoring, saved sessions and accounts.
10. **What's next.** More markets (an index, futures with margin, options), real-model runs of Agent B
    and memory, user testing with HKUST students, a public deployment and a write-up of methods and
    results.
