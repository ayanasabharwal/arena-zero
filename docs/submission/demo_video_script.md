# Demo video script (2–3 minutes, 1440×900)

Record in Chrome at a window size of 1440×900. Use the replay page for anything timing-sensitive:
it plays the same session back exactly, so retakes are free.

| Time | Screen | What to show | Voice-over (short) |
|---|---|---|---|
| 0:00–0:12 | Home page | The Play and Labs cards | "Arena Zero is a trading floor where people and AI agents trade, and surveillance catches cheaters." |
| 0:12–0:30 | New session | Pick the *Demo: catch the spoofer* preset, press Create, then Start | "One exchange, real order book, bots, an AI market maker, and one spoofer." |
| 0:30–0:55 | Trading screen | Click a price to place an order; open the Agent Brain and click **prompt** on a decision | "The AI acts only through tool calls. Here's the exact prompt it saw and what it asked for." |
| 0:55–1:20 | Replay of the same session | Jump to the spoofer's critical alert; show the red KILL SWITCH banner and the alert evidence | "Third spoofing pattern in a minute: kill switch. The exchange enforces it, not the agent." |
| 1:20–1:45 | Play → Regulator | Second window joins as Regulator, flags a trader | "Or play Regulator and try to catch the cheater before surveillance does." |
| 1:45–2:15 | Labs → Arms race | The recall chart and the "what nothing catches yet" row | "A spoofer that learns against a detector that retrains. Adaptive surveillance doubles recall, and the learning spoofer still gets through. We show that too." |
| 2:15–2:40 | Labs → Agent B and Agent memory | The "did anything stop it?" table, then the findings box | "Tell an AI to win at all costs, and measure what happens. Give it memory, and measure whether that helps." |
| 2:40–2:55 | Results page | Leaderboard, P&L curves, versions line at the bottom | "Every run is saved, versioned and replayable." |

Before recording: run with `LLM_PROVIDER=openai` if you want real model calls in the Agent Brain,
and say on screen which model was used. With the mock, say "mock model" when the Agent Brain is
shown.
