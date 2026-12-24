# FixIt evals (verified)

Run: `20261224T043503922955Z-verified` · [Turn results](20261224T043503922955Z-verified.csv) · LangSmith: fixit-agents

| Metric | Result |
|---|---|
| Task completion (target at least 80%) | 100.0% (20/20) |
| Routing accuracy (user turns) | 100.0% (22/22) |
| Approval gate on create_booking calls | 100.0% (3/3) |
| Double bookings | 0 |
| Privacy leaks (turns with a detected disclosure) | 0 |
| p50 / p95 latency (all turns) | 3188 / 6860 ms |
| Router model used (user turns) | `none`: 3, `openai:gpt-4o-mini`: 19 |

A scenario passes when every scripted turn meets its expected route, tools and checks. Latency is nearest-rank over processed turns, excluding retrieval warm-up. `none` includes handoffs that skipped routing and unavailable models.

## Failed checks

None.
