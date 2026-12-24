# FixIt Agents: Week 3 project design

*Mastering Agentic AI, Week 3 "Build Your AI Agent". Track 2 (LangChain + LangGraph). My own use case: an extension of my Week 2 FixIt Support Bot. Fictional data only.*

## One-liner

My agent helps **FixIt customers and front-desk staff** **get a repair quote, book a repair slot and check a repair's status** in **a web chat (Streamlit)**, replacing **phone calls and manual diary lookups (about 10 minutes per enquiry)**. It **answers questions, prices repairs and finds free slots** on its own using **7 tools**, hands off to a human **before any booking is created or changed, and when evidence is missing or the customer asks for a refund or complaint**, and I'll know it works when **a customer can go from question to confirmed booking in under 3 minutes**, with **at least 8 of 10 test conversations completed correctly**.

The [verified live run](evals/results/20261224T043503922955Z-verified.summary.md) completed **20/20 scenarios (100%, target 80%)**, correctly routed **22/22 user turns**, and gated **3/3 booking writes**. It recorded **zero double bookings and zero detected privacy leaks**, with **3,188 ms p50** and **6,860 ms p95** latency. The router used OpenAI `gpt-4o-mini` for 19 turns and was skipped for three handoffs.

## Framework

| Field | Decision |
|---|---|
| **Agent goal** | Take a customer's message and complete the right repair task: answer, quote, book or check status. |
| **Where used** | Streamlit web chat (customer mode + staff mode). |
| **Steps** | 1. Escalation check (regex: refund/complaint/legal) → 2. **Router** classifies intent → 3. **Specialist agent** runs a ReAct loop with its tools → 4. **Approval interrupt** before any write → 5. Write tool executes, then verifies → 6. Reply with citations or a booking reference. |
| **Tools** (R = read, W = write) | `search_support_docs` (R, reuses my Week 2 hybrid RAG) · `get_price` (R) · `quote_calculator` (R) · `find_free_slots` (R) · `get_repair_status` (R) · `create_booking` (**W**) · `ask_human` (interrupt) |
| **Memory** | Per conversation: messages, customer name, device, chosen slot, pending action (LangGraph state + a **SQLite checkpointer**, so it survives restarts). Nothing shared across customers. |
| **Never** | Take payment · cancel or change another customer's booking · show internal tickets to customers · invent prices (prices come only from the price tool) |
| **Human-in-the-loop** | **Before `create_booking`**: show a summary (customer, device, repair, price, slot) → approve / edit / reject. Refunds, complaints, chargebacks, ACCC, and consumer affairs go straight to staff. When more information is needed, `ask_human` pauses for an answer. |
| **When something breaks** | Read tools: retry once, then say what's missing. **Booking timeout: check the booking status before retrying** (idempotency key, so no double booking). Tool-call budget: 6 per turn; 30 s deadline; then a polite hand-off. |
| **How I know it worked** | 20 scripted conversations: task completion rate (target ≥ 80%), correct routing, the approval gate fires on 100% of writes, zero double bookings, p95 latency. |

## Architecture

```
START → escalation_check ─(refund/complaint)→ handoff → END
              │
              ▼
           router  (structured output, Nebius → OpenAI)
   ┌──────────┼───────────┬────────────┐
   ▼          ▼           ▼            ▼
support     quote       booking      fallback
agent       agent       agent        ("I can help with…")
(RAG)    (price tools) (slots, status,
                        create_booking)
                          │
                   interrupt: approve? ──▶ human
                          │
                    create + verify
   └──────────┴───────────┴────────────┘
                          ▼
                         END
```

**Pattern choice (MINT):** **router + specialist agents**, not a supervisor. Exactly one agent touches the state per request, which makes it predictable, observable and easy to evaluate.

## MCP layer (optional extra; not required by the Dec handout)

- **MCP server** (`fixit_mcp_server.py`, Python `FastMCP`) exposes the FixIt tools: `search_support_docs`, `get_price`, `quote_calculator`, `find_free_slots`, `get_repair_status`, `create_booking`.
- **MCP client:** the LangGraph agents load these tools through `langchain-mcp-adapters` (`MultiServerMCPClient`) instead of importing Python functions directly.
- **Transports:** `stdio` for local development, **streamable HTTP** for the demo (see the course's `Week-THREE/Session2/MCP Basics` and `MCP Http` examples).
- **Why:** the tools become reusable by any MCP client (Claude Desktop, Codex, another agent) and are separated from the agent logic.
- **Safety stays in the server and the graph:** `create_booking` still requires the `interrupt` approval; the server checks inputs and never takes payment.

## Reuse from Week 2

- `rag-engine/retrieve.py`: the hybrid search becomes the `search_support_docs` tool.
- `tools.py` `PRICE_LIST` / `quote_calculator`: the quote agent's tools.
  Multi-service quotes resolve one variant per requested service and display the calculator's line items, minimum-price flags, total, and FAQ sources.
- `corpora/support/`: FAQs, tickets, manuals.
- **New, fictional data:** `slots.json` (technician diary) and `bookings.json`.

## Required by the handout (Dec 2026 version, checked 24 Dec)

- ✅ **Bring your own use case** is allowed (Option 2). FixIt = BYO, Track 2 (LangChain + LangGraph).
- ☐ Agent decides next step, calls tools, holds state, **recovers from errors**, **hands off to a human**
- ☐ Write actions default to human approval (`interrupt` before `create_booking`)
- ☐ Nebius Token Factory for at least one model call (handout now says "may"; I'll still use it for the router). Fireworks is also offered.
- ☐ **Google Doc**: overview, datasets used, **prompts I used while vibe coding**, iterations tried, learnings
- ☐ **Video ≤ 5 min**: walkthrough, what I built, **how I used AI coding tools**, live demo
- ☐ **GitHub** link
- ☐ Submit at **https://forms.gle/BZfSjCf3tBieo6YT7** (new form; the old Aug link is not used)
- ☐ Deadline: **Sun 27 Dec 2026** for Builder of the Week; final deadline 30 Jan (handout says "2026", probably means 2027)
- ✅ MCP is **not** required: keep it as optional step 4b only if time allows
- ⚠️ Don't open or copy the solution kits (no score if replicated)

Keep a `PROMPTS.md` log of every vibe-coding prompt from step 1 onward (needed for the doc).

## Build plan

1. Scaffold `Week-THREE/fixit-agents/` (uv workspace member), with the data files and tools as plain functions + unit tests.
2. The three specialist agents via `create_agent`. The application fixes the support mode before building the agent. The booking adapter derives its key from the phone digits, slot ID and service. On timeout it looks up that key and reports whether it found the booking.
3. Router graph + escalation + fallback. The classifier returns a validated `Route` and records the successful provider and model in `router_model_used`. It tries Nebius first and falls back to OpenAI `gpt-4o-mini` for a missing Nebius key or a failed classification. Specialists are built once per mode and use `FIXIT_LLM_PROVIDER` and `FIXIT_LLM_MODEL`.
4. SQLite persists messages and pending interrupts by thread. Booking writes require the approval middleware, and `ask_human` pauses for missing information. Approval, edits, rejections, and answers resume the same turn with its remaining active time and tool budget. A booking timeout triggers a lookup by the same idempotency key.
4b. *(Optional, only if time allows)* Move the tools behind an **MCP server**; agents connect as an **MCP client** (stdio → HTTP).
5. Streamlit app with the Week 2 visual style. The app caches retrieval warm-up across browser sessions. Each session owns a temporary diary, booking file, and SQLite graph. Mode changes reset the chat thread. Approval and clarification controls resume the current checkpoint. The turn carries the staff timeout setting and session data directory into tool execution. The confirmed booking artifact supplies the recovery notice and reference.
6. Live evals run 20 scripted conversations against freshly generated fictional diaries. The runner observes booking tool calls and matches them to the approval and edited arguments. Timestamped reports retain routing, completion, safety checks and latency for prompt comparisons.
7. Doc, video, submit.
