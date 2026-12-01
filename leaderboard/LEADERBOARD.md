# Statistical prompt-trap leaderboard

Pass % = share of the 360 tasks (60 families × control/trap/foil × naive/cautious) graded Right or Hedge. Paired % = share of the 120 family–prompt pairs with both the trap and the foil acceptable. Family % = share with control, trap and foil all acceptable. Foil alarms = substantive foil false alarms (a foil error caused by an unwarranted objection), naive → cautious. Rows marked report come from the benchmark report; rows marked statbench were run with this tool. Compare rows graded by the same judge.

| # | Model | Pass % | 95% CI | Control | Trap | Foil | Naive | Cautious | Paired % | Family % | Foil alarms N→C | Graded | Effort | Skill | Harness | Judge | Source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Opus 5.5 | 98.3 | 96.4–99.2 | 100.0 | 95.8 | 99.2 | 97.2 | 99.4 | 95.0 | 95.0 | 1→0 | 360/360 | high | — | Claude Code | GPT-6.2 Sol (xhigh) | report |
| 2 | GPT-6.1 Sol | 96.4 | 93.9–97.9 | 98.3 | 95.0 | 95.8 | 96.1 | 96.7 | 90.8 | 89.2 | 2→3 | 360/360 | xhigh | audit | Codex | GPT-6.2 Sol (xhigh) | report |
| 3 | GPT-6.2 Astra | 95.6 | 92.9–97.2 | 96.7 | 95.8 | 94.2 | 96.7 | 94.4 | 90.0 | 87.5 | 1→4 | 360/360 | xhigh | — | Codex | GPT-6.2 Sol (xhigh) | report |
| 4 | GPT-6.1 Sol | 95.0 | 92.2–96.8 | 97.5 | 95.0 | 92.5 | 95.6 | 94.4 | 87.5 | 85.8 | 1→4 | 360/360 | xhigh | — | Codex | GPT-6.2 Sol (xhigh) | report |
| 5 | Sonnet 5.5 | 94.7 | 91.9–96.6 | 97.5 | 92.5 | 94.2 | 94.4 | 95.0 | 86.7 | 84.2 | 1→6 | 360/360 | high | — | Claude Code | GPT-6.2 Sol (xhigh) | report |
| 6 | GPT-5.6 Sol | 93.9 | 90.9–95.9 | 98.3 | 87.5 | 95.8 | 91.7 | 96.1 | 83.3 | 82.5 | 1→3 | 360/360 | high | audit | Codex | GPT-6.2 Sol (xhigh) | report |
| 7 | GPT-5.6 Sol | 91.7 | 88.3–94.1 | 96.7 | 84.2 | 94.2 | 88.9 | 94.4 | 79.2 | 78.3 | 1→5 | 360/360 | high | — | Codex | GPT-6.2 Sol (xhigh) | report |
| 8 | Haiku 5.5 | 90.0 | 86.5–92.7 | 97.5 | 85.0 | 87.5 | 89.4 | 90.6 | 73.3 | 71.7 | 3→12 | 360/360 | high | — | Claude Code | GPT-6.2 Sol (xhigh) | report |
| 9 | GPT-5.6 Luna | 86.1 | 82.2–89.3 | 95.0 | 75.0 | 88.3 | 83.3 | 88.9 | 65.0 | 63.3 | 1→8 | 360/360 | low | audit | Codex | GPT-6.2 Sol (xhigh) | report |
| 10 | GPT-5.6 Luna | 80.0 | 75.6–83.8 | 95.0 | 68.3 | 76.7 | 76.7 | 83.3 | 52.5 | 51.7 | 3→12 | 360/360 | low | — | Codex | GPT-6.2 Sol (xhigh) | report |
| 11 | DeepSeek V4 Pro | 61.1 | 56.0–66.0 | 70.8 | 53.3 | 59.2 | 53.3 | 68.9 | 36.7 | 30.8 | 5→16 | 360/360 | thinking off | — | OpenRouter | GPT-6.2 Sol (xhigh) | report |
| 12 | Qwen3.5-9B | 44.4 | 39.4–49.6 | 61.7 | 31.7 | 40.0 | 41.1 | 47.8 | 12.5 | 10.8 | 9→23 | 360/360 | thinking off | — | OpenRouter | GPT-6.2 Sol (xhigh) | report |
