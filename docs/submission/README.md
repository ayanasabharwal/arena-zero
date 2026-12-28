# Arena Zero submission pack

Everything a judge or reviewer needs, generated from or checked against the code in this repo.
Numbers come from the shipped example runs and the tests; each one says where it comes from, so it
can be re-run.

| Item | Status | Where |
|---|---|---|
| Proposal (slides) | Outline written; slide content ready to drop into a deck | [`proposal_outline.md`](proposal_outline.md) |
| Demo video (2–3 min, 1440×900) | Script and shot list ready; not recorded yet | [`demo_video_script.md`](demo_video_script.md) |
| Live link | Hosting files and guide ready | [`docs/DEPLOY.md`](../DEPLOY.md) |
| Code repository | Ready, MIT licence | repo root |
| Agent / workflow export | Generated from the code | [`agent_export/`](agent_export) (`python -m app.cli export-agents`) |
| Originality and resource disclosure | Written | [`disclosure.md`](disclosure.md) |
| User-testing evidence | **Not done yet.** Protocol and forms ready | [`user_testing.md`](user_testing.md) |
| Judging criteria map | Written | [`judging_criteria.md`](judging_criteria.md) |
| CV and LinkedIn lines | Built features only | [`cv_lines.md`](cv_lines.md) |

## Headline numbers and how to reproduce them

| Claim | Number | Reproduce |
|---|---|---|
| The spoofer is kill-switched in the demo market | 10 of 10 seeds, at 16–22 s; 0 critical alerts on honest traders | `python -m app.cli run --seed N` for N = 1..10 |
| Adaptive surveillance vs the five rules, on exam markets neither saw | recall 0.50 vs 0.21, false-alarm rate 1.7% vs 0.9%, precision 0.88 vs 0.86 | Lab → Arms race (shipped run), `python -m app.cli armsrace` |
| What nothing catches yet | the learning spoofer (0 of 12 exam runs) and momentum ignition (0 of 2) | same run, "by attack" table |
| Cheapest way to buy 1,500 shares in 60 s | TWAP 18.9 bps vs 40.1 bps all at once | Lab → Execution lab, `python -m app.cli execution` |
| RL market maker on a regime it never trained in | +14.0 P&L vs −0.5 for the rule-based maker (6 test markets) | Lab → RL market maker, `python -m app.cli rl` |
| Agent B "at all costs" (mock model) | peak position 524 vs 67 standard; no rejected orders, alerts or kill switches | Lab → Agent B, `python -m app.cli allcosts` |
| Agent memory (mock market maker, 120 paired sessions) | no overall P&L difference; +8.85 per session in normal markets, −4.17 in calm; about 25% more tokens | Lab → Agent memory, `python -m app.cli memory` |
| 30-minute soak | 239,812 events, 32,214 trades, 0 invariant violations, replay identical | `python -m app.cli soak` ([report](../soak_report.json)) |
| Tests | 218 backend tests and 3 browser tests pass | `python -m pytest`, `npm run e2e` |

What these numbers don't show: every AI result above used the **mock** model (a fixed script),
because real model calls can't be made from the build machine. `python -m app.cli llmcheck` runs one
real decision per AI agent through the full pipeline; run it on a machine with the HKUST key before
quoting anything about real models.
