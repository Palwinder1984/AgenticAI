# fixit-agents: guidance for AI coding agents (Codex, Claude)

Week 3 project "Build Your AI Agent" (Mastering Agentic AI, Track 2: LangChain + LangGraph).
**Read first:** [DESIGN.md](DESIGN.md) (the agreed design), [README.md](README.md) (status), [fixit/tools.py](fixit/tools.py).

## What this is

A router + specialist agents for a fictional repair shop: answer (RAG), quote, book a slot, check repair status.
Pattern: `escalation_check → router → support | quote | booking | fallback`. Human approval (`interrupt`) before any write.
Follow MINT: the simplest design that works. Don't add agents, frameworks or MCP unless the step asks for it.

## Rules

- Work **one build step at a time** (see "Build plan" in DESIGN.md). Don't start the next step unless asked.
- **Tools live in `fixit/tools.py`** as plain functions with good docstrings (the docstring is the tool description the model reads). Keep them intent-shaped. Don't change their behaviour without updating the tests.
- **Prices only from `PRICE_LIST`** (imported from `Week-TWO/rag-engine/tools.py`). The model must never invent prices.
- **`create_booking` is the only write tool.** It must always sit behind the human approval interrupt. On `BookingTimeout`, call `find_booking_by_key` before retrying (never double-book).
- `get_repair_status` must keep the phone check, with the same error for "wrong phone" and "not found".
- Never take payments, never change another customer's booking, never show internal tickets in customer mode.
- **Models:** load the root `.env` with `python-dotenv`. The router tries Nebius Token Factory first and falls back to OpenAI `gpt-4o-mini`. Specialists use `FIXIT_LLM_PROVIDER` and `FIXIT_LLM_MODEL`, defaulting to `openai` and `gpt-4o-mini`. Never print key values.
- Reuse the Week 2 code (`Week-TWO/rag-engine`: `retrieve.py`, `tools.py`, `config.py`) by importing it. Don't edit Week 2 files.
- Data in `data/` is fictional. Tests use a temp copy (`FIXIT_DATA_DIR`). Never let tests change `data/`.

## Commands (from the repo root `Agentic-AI-Apps`)

```powershell
uv sync --all-packages                                    # never plain `uv sync`
uv run --package fixit-agents pytest Week-THREE/fixit-agents -q
uv run python Week-THREE/fixit-agents/scripts/make_data.py   # rebuild fictional data
```

## Definition of done for every change

1. All tests pass (add tests for new behaviour, including one failure case).
2. README.md status ticked for the finished step.
3. Append the prompt you were given and a one-line result to [PROMPTS.md](PROMPTS.md) (Tool: Codex).
4. Summarise what changed and what to try next. Don't commit or push.
