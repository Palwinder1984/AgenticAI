# FixIt Agents: Week 3 project design

*Mastering Agentic AI, Week 3 "Build Your AI Agent". Track 2 (LangChain + LangGraph). My own use case: an extension of my Week 2 FixIt Support Bot. Fictional data only.*

## One-liner

My agent helps **FixIt customers and front-desk staff** **get a repair quote, book a repair slot and check a repair's status** in **a web chat (Streamlit)**, replacing **phone calls and manual diary lookups (about 10 minutes per enquiry)**. It **answers questions, prices repairs and finds free slots** on its own using **7 tools**, hands off to a human **before any booking is created or changed, and when evidence is missing or the customer asks for a refund or complaint**, and I'll know it works when **a customer can go from question to confirmed booking in under 3 minutes**, with **at least 8 of 10 test conversations completed correctly**.

## Framework

| Field | Decision |
|---|---|
| **Agent goal** | Take a customer's message and complete the right repair task: answer, quote, book or check status. |
| **Where used** | Streamlit web chat (customer mode + staff mode). |
| **Steps** | 1. Escalation check (regex: refund/complaint/legal) → 2. **Router** classifies intent → 3. **Specialist agent** runs a ReAct loop with its tools → 4. **Approval interrupt** before any write → 5. Write tool executes, then verifies → 6. Reply with citations or a booking reference. |
| **Tools** (R = read, W = write) | `search_support_docs` (R, reuses my Week 2 hybrid RAG) · `get_price` (R) · `quote_calculator` (R) · `find_free_slots` (R) · `get_repair_status` (R) · `create_booking` (**W**) · `ask_human` (interrupt) |
| **Memory** | Per conversation: messages, customer name, device, chosen slot, pending action (LangGraph state + a **SQLite checkpointer**, so it survives restarts). Nothing shared across customers. |
| **Never** | Take payment · cancel or change another customer's booking · show internal tickets to customers · invent prices (prices come only from the price tool) |
| **Human-in-the-loop** | **Before `create_booking`**: show a summary (device, repair, price, slot) → approve / edit / cancel. Also: refunds and complaints go straight to staff; a missing date or device → `ask_human`. |
| **When something breaks** | Read tools: retry once, then say what's missing. **Booking timeout: check the booking status before retrying** (idempotency key, so no double booking). Tool-call budget: 6 per turn; 30 s deadline; then a polite hand-off. |
| **How I know it worked** | 20 scripted conversations: task completion rate (target ≥ 80%), correct routing, the approval gate fires on 100% of writes, zero double bookings, p95 latency. |

## Architecture

```
START → escalation_check ─(refund/complaint)→ handoff → END
              │
              ▼
           router  (structured output; Nebius model)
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

## MCP layer (likely in the new handout; Week 3 Session 2)

- **MCP server** (`fixit_mcp_server.py`, Python `FastMCP`) exposes the FixIt tools: `search_support_docs`, `get_price`, `quote_calculator`, `find_free_slots`, `get_repair_status`, `create_booking`.
- **MCP client:** the LangGraph agents load these tools through `langchain-mcp-adapters` (`MultiServerMCPClient`) instead of importing Python functions directly.
- **Transports:** `stdio` for local development, **streamable HTTP** for the demo (see the course's `Week-THREE/Session2/MCP Basics` and `MCP Http` examples).
- **Why:** the tools become reusable by any MCP client (Claude Desktop, Codex, another agent) and are separated from the agent logic.
- **Safety stays in the server and the graph:** `create_booking` still requires the `interrupt` approval; the server checks inputs and never takes payment.

## Reuse from Week 2

- `rag-engine/retrieve.py`: the hybrid search becomes the `search_support_docs` tool.
- `tools.py` `PRICE_LIST` / `quote_calculator`: the quote agent's tools.
- `corpora/support/`: FAQs, tickets, manuals.
- **New, fictional data:** `slots.json` (technician diary) and `bookings.json`.

## Required by the handout

- ☐ A Nebius Token Factory model for at least one call (the router)
- ☐ Write actions behind human approval (`interrupt`)
- ☐ Error handling beyond the happy path
- ☐ Google Doc + video (≤ 5 min) + GitHub link → https://forms.gle/HMgTU7zy6UJ8XkJX6
- ☐ Confirm the real deadline on Discord (the handout still says the August cohort's date)

## Build plan

1. Scaffold `Week-THREE/fixit-agents/` (uv workspace member), with the data files and tools as plain functions + unit tests.
2. The three specialist agents via `create_agent`.
3. Router graph + escalation + fallback.
4. `interrupt` approval + SQLite checkpointer + booking verify/idempotency.
4b. Move the tools behind an **MCP server**; agents connect as an **MCP client** (stdio → HTTP).
5. Streamlit app (reuse the Week 2 UI).
6. 20-scenario eval script.
7. Doc, video, submit.
