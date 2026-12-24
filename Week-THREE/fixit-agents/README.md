# FixIt Agents (Week 3)

Router + specialist agents that **answer, quote, book and track repairs** for a fictional repair shop.
Extends my Week 2 FixIt Support Bot (`Week-TWO/rag-engine`). Design: [DESIGN.md](DESIGN.md).
All data is fictional.

## Status

- [x] Step 1: data (`data/`), the 7 tools (`fixit/tools.py`), unit tests (`tests/`)
- [x] Step 2: specialist agents · [x] 3: router graph · [x] 4: approval + checkpointer
- [x] 5: Streamlit · [x] 6: evals · [ ] 7: doc + video

`fixit.graph.ask(message, mode="customer", thread_id=None)` adds a message
and returns `status`, `thread_id`, `reply`, `route`, `confidence`,
`router_model_used`, `tools_called`, and `latency_ms`. Refunds, complaints,
chargebacks, ACCC, consumer affairs, and legal requests go straight to handoff.
Router confidence below 0.60 goes to fallback. Each turn allows six tool calls
and 30 seconds. Exceeding the tool, time, or recursion limit returns a message
directing the customer to the FixIt front desk.

Keep the returned `thread_id` for follow-ups. Messages and pending reviews
survive restarts in `data/checkpoints.sqlite`, or in the directory configured
by `FIXIT_DATA_DIR`. Use a separate thread for each conversation and mode.
Each new turn starts with a fresh budget, and time spent waiting at a pause
does not count against the deadline.

- `needs_approval` includes a booking `summary` with pricing and the slot date
  and time. A batch returns `summaries` for all proposed bookings. Review
  before calling `resume(thread_id, "approve")` or `resume(thread_id, "reject")`.
  For a single proposal, `resume(thread_id, "edit", edits={"slot_id": "S-0004"})`
  applies and authorizes that edit.
- `needs_input` includes the agent's `question`. Answer it with
  `resume(thread_id, "input", edits="Your answer")`.
- `done` means the turn returned a reply. Booking timeouts are checked against
  the saved booking before reporting an outcome.

## Model settings

Specialists read `FIXIT_LLM_PROVIDER` and `FIXIT_LLM_MODEL` from the root
`.env`. They default to `openai` and `gpt-4o-mini` with `OPENAI_API_KEY`.
For OpenRouter, set `FIXIT_LLM_PROVIDER=openrouter` and provide
`OPENROUTER_API_KEY`. The default model maps to `openai/gpt-4o-mini` there.
`LLM_PROVIDER` and `LLM_MODEL` belong to Week 2.

The router first tries Nebius using `NEBIUS_API_KEY`, `NEBIUS_BASE_URL` and
`NEBIUS_MODEL`. A blank Nebius key or a failed classification sends the request
to OpenAI `gpt-4o-mini` using `OPENAI_API_KEY`, independently of specialist settings.
The router node returns a validated `Route(route, reason, confidence)` in
`state["route"]` and records `nebius:<model>` or `openai:gpt-4o-mini` in
`state["router_model_used"]`. If neither provider succeeds, it returns
the `fallback` route with `router_model_used=None`.

## Run the app

From the repository root, with the workspace dependencies installed:

```bash
uv run streamlit run Week-THREE/fixit-agents/app.py
```

The app warms retrieval once per server process before the first chat turn.
Customer and staff modes start separate threads. Each browser session gets
its own temporary bookings, slots, and SQLite checkpoints. **New conversation**
clears the chat while keeping that session's demo bookings available for status
checks. Switch to **Staff** and enable **Simulate booking timeout** before
approving a booking to see the recovery message.

## Tests and smoke scripts

The graph smoke script warms retrieval once at startup, before any timed turn.

```bash
# from the repo root (Agentic-AI-Apps), once:
uv sync --all-packages
# tests
uv run --package fixit-agents pytest Week-THREE/fixit-agents -q
# live graph smoke test with an approved booking on temporary data
uv run --package fixit-agents python Week-THREE/fixit-agents/scripts/smoke_graph.py
# live specialist smoke test (uses FIXIT_LLM_PROVIDER and its API key from the root .env)
uv run --package fixit-agents python Week-THREE/fixit-agents/scripts/smoke_agents.py
# rebuild the fictional data
uv run python Week-THREE/fixit-agents/scripts/make_data.py
```

## Live evaluations

Run all 20 scripted conversations from the repository root:

```bash
uv run --package fixit-agents python Week-THREE/fixit-agents/evals/run_evals.py --label baseline
```

Each scenario starts with newly generated fictional bookings, slots and a SQLite
checkpoint in a temporary directory. A configured `LANGSMITH_API_KEY` enables
tracing for this run in the `fixit-agents` project. Retrieval warms before timing.
Reports in `evals/results/` include a timestamped CSV and Markdown summary.
[`summary.md`](evals/results/summary.md) shows the latest run. Use a new label after a prompt change to keep
the two runs easy to compare. The runner exits nonzero if completion is below
80%, no booking writes were observed, or an approval, duplicate or privacy
check fails.
