# System design

The design of every project in this repository: what each app is made of, how data flows through it, and the decisions taken before and during the build.

## Projects

| Week | Project | What it is | Design |
| --- | --- | --- | --- |
| 1 | [Stock Portfolio App](../Week-ONE/Stock-Portfolio-App/) | Streamlit dashboard for US and ASX trades valued in AUD, with Yahoo Finance prices and XIRR | [Architecture and decisions](stock-portfolio-app.md) |
| 1 | [Repair Job Insights](../Week-ONE/Repair-Job-Insights/) | Streamlit dashboard for repair workload, turnaround, revenue and ratings | [Architecture and decisions](repair-job-insights.md) |
| 2 | [FixIt support bot (rag-engine)](../Week-TWO/rag-engine/) | RAG customer support bot: hybrid search, LangGraph flow, escalation, evaluations, Streamlit chat | [Architecture and decisions](fixit-rag-engine.md) |
| 3 | [FixIt Agents](../Week-THREE/fixit-agents/) | Streamlit repair chat with specialist routing, quotes, bookings, approval, and per-session demo data | [Architecture and decisions](../Week-THREE/fixit-agents/DESIGN.md) |

Course demos and practice notebooks are kept for learning and have no design of their own: [Week 1 LangChain basics](../Week-ONE/LangChain/), [Week 2 Session 1 RAG notebooks](../Week-TWO/Session1/), [LangChain Essentials](../LangChain-Essentials/) and the [Playground](../Playground/).

## How the repository fits together

```mermaid
flowchart TD
    subgraph WS["Agentic-AI-Apps · one uv workspace"]
        ENV[(".env (git-ignored)<br/>API keys and model settings")]
        VENV[(".venv + uv.lock<br/>one shared environment")]

        subgraph W1["Week 1 · data apps"]
            SP["Stock Portfolio App<br/>app.py · portfolio.py · market.py"]
            RJ["Repair Job Insights<br/>app.py · analytics.py · data.py"]
        end

        subgraph W2["Week 2 · RAG"]
            RAG["rag-engine<br/>ingest · retrieve · graph · app · run_evals"]
        end

        DEMO["Course demos and notebooks"]
        SD["system-design/<br/>this folder"]
    end

    YF["Yahoo Finance"]
    LLM["LLM provider (OpenRouter)"]
    HF["Hugging Face models<br/>run locally"]
    GH["GitHub<br/>Palwinder1984/AgenticAI"]

    ENV --> RAG
    ENV --> DEMO
    VENV --> SP
    VENV --> RJ
    VENV --> RAG
    YF --> SP
    RAG --> LLM
    RAG --> HF
    WS -->|"git push (no keys, no private data)"| GH
```

## Decisions shared by all projects

| Decision | Why |
| --- | --- |
| One uv workspace with a single `.venv`, `uv.lock` and `.env` at the root | One install and one place for keys; run apps with `uv run` from their own folder. |
| Keys only in a git-ignored `.env`; `.env.example` holds dummy values | Nothing secret reaches GitHub. |
| Synthetic or fictional data in every project | No real customer, employer or personal financial data in a public repo. |
| Course material without a licence stays local (git-ignored) | Respect the authors' rights; only my own code and notes are published. |
| Separate modules for data, logic and UI | Each part can be tested and changed on its own. |
| Plan first, then build, then verify against a written check | See [AGENTS.md](../AGENTS.md). |

When a change alters a project's modules, data flow or rules, update that project's design file in the same commit.
