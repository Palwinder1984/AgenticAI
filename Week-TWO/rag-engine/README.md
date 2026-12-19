# FixIt Support Bot: Customer Support KB with Hybrid Search

**Week 2 project, Mastering Agentic AI (The Gen Academy), Use case 4, Track 2 (LangChain + LangGraph)**

A support bot for **FixIt Tech Repairs**, a fictional computer and phone repair shop. It answers pricing, warranty, troubleshooting and repair-history questions from FAQs, past tickets and laptop manuals, using **hybrid search** (keyword + semantic). When it is not sure, it **hands off to a human** instead of guessing.

> My RAG app helps **customers and support staff of a small computer and phone repair shop** answer **pricing, warranty, troubleshooting and repair-history questions** from **60 FAQs, 150 past support tickets and 4 laptop manuals (991 chunks)** in **a web chat widget (Streamlit)** with **≥ 90% faithfulness, ≥ 80% first-contact resolution and a median answer time under 6 seconds**.

![FixIt bot flow](docs/FixIt%20bot%20flow.png)

## Results (final run, v3, 22 test questions)

| Metric | Target | Result |
|---|---|---|
| Groundedness (faithfulness) | ≥ 90% | **100%** |
| First-contact resolution | ≥ 80% | **82%** |
| Median answer time | < 6 s | **4.0 s** |
| Internal-ticket leaks to customers | 0 | **0** |
| Retrieval recall: hybrid vs best single method | better than both | **82% vs 72%** |
| Correctness (LLM judge) | ≥ 85% (stretch) | 78% |
| Completeness | ≥ 85% (stretch) | 72% |

Full results: [`evals/results/`](evals/results/) (final runs: `generation_20261217-1825`, `retrieval_20261217-1801`, `oracle_20261217-1805`).

## How it works

| Step | What happens | File |
|---|---|---|
| Ingest | FAQs (one chunk per Q&A), tickets (one chunk per ticket), manuals (110-token chunks, 20 overlap, whole page kept as parent text). Every chunk gets source, type, audience and date metadata. | `ingest.py` |
| Route | Regex rules escalate refunds, complaints and legal issues (English, Hindi, Punjabi); the LLM then classifies the question and rewrites it to stand alone. | `graph.py`, `prompts.py` |
| Retrieve | Audience filter (customers never see internal tickets) → dense search (Chroma + multilingual MiniLM) + BM25 keyword search → weighted RRF → top 5, plus the linked "exception" FAQ. | `retrieve.py` |
| Grade | The LLM checks the evidence is sufficient; one query rewrite, then an honest hand-off. | `graph.py` |
| Generate | gpt-4o-mini (via OpenRouter, temperature 0) answers only from tagged evidence, with citations. Quote questions call a price calculator tool. | `graph.py`, `tools.py` |
| Check | Citation check, then a leak check, before the answer is shown. | `graph.py` |
| App | Streamlit chat with customer and staff modes, memory per conversation and a trace view. | `app.py` |
| Evals | Retrieval, generation (LLM judge) and oracle tests on 22 labelled questions. | `run_evals.py`, `evals/support_questions.csv` |

Design decisions and diagrams: [`system-design/fixit-rag-engine.md`](../../system-design/fixit-rag-engine.md)

## Run it

This folder is a member of the repo's shared **uv workspace** (one `.venv` at the repo root).

```powershell
# from the repo root, once
uv sync --all-packages
copy .env.example .env        # then add your OPENROUTER_API_KEY

# from Week-TWO/rag-engine
cd Week-TWO/rag-engine
uv run python ingest.py                          # build the index (once)
uv run python graph.py "What is your warranty on repairs?"
uv run python graph.py --chat                    # multi-turn chat in the terminal
uv run streamlit run app.py                      # web chat UI
uv run python run_evals.py --stage all           # evaluation
```

Settings (`EMBED_MODEL`, `LLM_PROVIDER`, `LLM_MODEL`) are in [`.env.example`](.env.example). Never commit `.env`.

## Data

| Source | Size | Audience |
|---|---|---|
| `corpora/support/faqs.md` | 60 FAQs | public |
| `corpora/support/tickets.csv` | 150 tickets (T-0001 to T-0150) | internal (staff only) |
| `corpora/support/manuals/*.pdf` | 4 laptop manuals, about 208 pages | public |

All business names, prices, tickets and customers are **invented**. No real customer or employer data is used.

**Manuals are not committed.** They are public user guides from the manufacturers' support sites. Download them and save them with these names in `corpora/support/manuals/`:

| File name | Manual (search the manufacturer's support site) |
|---|---|
| `dell-inspiron-15.pdf` | Dell Inspiron 15 3515 |
| `dell-latitude-15.pdf` | Dell Latitude 3520 |
| `hp-laptop-user-guide.pdf` | HP Laptop User Guide |
| `lenovo-thinkpad-t14.pdf` | Lenovo ThinkPad T14 user guide |

The bot still runs without them, using FAQs and tickets only.

## Screenshots

| | |
|---|---|
| ![Answer with citation](docs/screenshots/08-app-answer-warranty.jpg) | ![Escalation](docs/screenshots/11-app-escalation.jpg) |
| ![Hindi question](docs/screenshots/12-app-hindi.jpg) | ![Staff trace](docs/screenshots/14-app-staff-trace.jpg) |

More in [`docs/screenshots/`](docs/screenshots/).
