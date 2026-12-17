# FixIt support bot (rag-engine): architecture

Week 2 project, Track 2 (LangChain + LangGraph), use case 4: a customer support knowledge base with hybrid search and escalation for FixIt Tech Repairs, a fictional repair shop. Code: [Week-TWO/rag-engine](../Week-TWO/rag-engine/).

![Flow of one question](../Week-TWO/rag-engine/docs/FixIt%20bot%20flow.png)

## 1. Ingestion (offline, `ingest.py`)

```mermaid
flowchart LR
    subgraph SRC["corpora/support"]
        F[("faqs.md<br/>60 FAQs · public")]
        T[("tickets.csv<br/>150 tickets · internal")]
        M[("manuals/*.pdf<br/>4 laptop manuals · public")]
    end

    subgraph ING["ingest.py"]
        L["Load per format<br/>one chunk per FAQ and per ticket"]
        C["Clean and chunk manuals<br/>110 tokens, 20 overlap, page kept as parent_text"]
        MD["Add metadata<br/>doc_id, type, audience, title, updated, related_ids"]
        V["validate<br/>duplicates, audience values, empty chunks, broken links"]
    end

    subgraph OUT["data/ (git-ignored)"]
        CH[("Chroma vector store<br/>MiniLM multilingual, 384 dims")]
        J[("chunks.jsonl<br/>source for BM25")]
        MF[("manifest.json<br/>model, counts, git commit")]
    end

    F --> L
    T --> L
    M --> C --> MD
    L --> MD --> V
    V -->|"991 chunks"| CH
    V --> J
    V --> MF
```

## 2. Answering a question (online, `graph.py` with LangGraph)

```mermaid
flowchart TD
    Q["Question<br/>app.py (Streamlit) or graph.py CLI"]
    S["start<br/>reset per-question state, keep history"]
    R{"route<br/>escalation rules first,<br/>then LLM: intent + language"}
    ESC["escalate<br/>ticket FX-..., logged to data/escalations.csv"]
    RET["retrieve (retrieve.py)<br/>audience filter, dense + BM25, RRF,<br/>related FAQs, top 5, leak check"]
    QT["quote_calculator (tools.py)<br/>fixed price list"]
    G{"grade<br/>is the evidence sufficient?"}
    RW["rewrite once<br/>better search words"]
    GEN["generate (prompts.py)<br/>answer or clarify, cited, in the customer's language"]
    CK{"citation check<br/>every id was sent?"}
    HO["handoff<br/>honest 'not in our docs'"]
    FIN["finish<br/>save turn to memory (InMemorySaver per thread)"]

    Q --> S --> R
    R -->|"refund / complaint / account"| ESC
    R -->|"lookup or quote"| RET
    RET -.->|"quote intent"| QT
    RET --> G
    G -->|"answer or clarify"| GEN
    G -->|"insufficient, first time"| RW --> RET
    G -->|"insufficient after retry or over 30 s"| HO
    GEN --> CK
    CK -->|"ok"| FIN
    CK -->|"invalid citation"| ESC
    ESC --> FIN
    HO --> FIN
```

## 3. Evaluation (`run_evals.py`)

```mermaid
flowchart LR
    QS[("evals/support_questions.csv<br/>22 labelled questions")]
    S1["Stage 1: retrieval<br/>dense vs BM25 vs hybrid vs hybrid+rerank<br/>recall, hit@5, MRR, leaks"]
    S2["Stage 2: generation<br/>full bot + LLM judge<br/>FCR, groundedness, correctness, latency"]
    OR["Oracle test<br/>perfect evidence, to blame search or LLM"]
    RES[("evals/results/<br/>CSV per question + summary.md")]
    QS --> S1 --> RES
    QS --> S2 --> RES
    QS --> OR --> RES
```

## Modules

| File | Responsibility |
| --- | --- |
| `config.py` | All settings from `.env`: models, k values, weights, `get_llm`, `ask_structured` |
| `ingest.py` | Load, clean, chunk, label, validate and store the corpus |
| `retrieve.py` | Audience filter, dense + BM25 search, RRF fusion, optional rerank, related FAQs, leak check |
| `prompts.py` | All prompts, versioned (`PROMPT_VERSION`), evidence blocks, hand-off templates |
| `tools.py` | Deterministic price calculator |
| `graph.py` | The LangGraph flow, escalation rules, memory per conversation |
| `app.py` | Streamlit chat: customer and staff modes, cards, citations, feedback, trace |
| `run_evals.py` | Two-stage evaluation and oracle test |

## Decisions

| Decision | Why |
| --- | --- |
| Hybrid search (dense + BM25) merged with RRF | Customers type ticket ids and model names (BM25 wins) and describe problems in their own words (dense wins). Hybrid had the best final recall: 82% vs 72% for either alone. |
| Cross-encoder reranker built but off by default | The ablation showed it lowered final recall (82% to 75%) and added about 380 ms on this corpus. |
| Audience filter in code, before search, plus a leak check after | Internal tickets must never reach a customer, whatever the prompt says. 0 leaks in every run. |
| Escalation by fixed rules only (en, hi, pa) | Refunds and complaints must always reach a person; an LLM router once escalated a warranty question. |
| Grade for sufficiency, one rewrite, then an honest hand-off | Design the "I don't know" path first: groundedness stayed at 100%. |
| Prices only from `quote_calculator` | LLMs make arithmetic mistakes; money comes from code. |
| Linked rule and exception FAQs (`related_ids`) | Warranty rules and their exceptions are retrieved together. |
| Small-to-big for manuals | Search 110-token chunks, give the LLM the whole page. |
| Multilingual MiniLM embeddings, run locally | Hindi and Punjabi support with no embedding API cost. |
| Switching customer/staff mode starts a new conversation | Staff answers never stay on screen or in memory for a customer. |
| No Graph RAG | Support questions are single-hop look-ups; the one relationship that matters (rule and exception) is handled by metadata. |

Results and iterations v1 to v3 are in the [evaluation summaries](../Week-TWO/rag-engine/evals/results/). Back to the [system design overview](README.md).
