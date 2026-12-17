# FixIt RAG evaluation, 20261217-1752

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 · llm=openrouter:openai/gpt-4o-mini · prompt_version=v2 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-17T17:52:27 · index_commit=a5810dd

## Stage 1: retrieval (did we find the right evidence?)
20 questions with labelled evidence. Recall counts evidence *units* (alternatives allowed). Final = what the LLM sees.

| Config | Candidate recall@20 | Final-context recall | Hit@5 | MRR | Avg chunks sent | Eligibility violations | Avg ms |
|---|---|---|---|---|---|---|---|
| dense | 90% | 72% | 75% | 0.66 | 5.0 | 0 | 22 |
| bm25 | 82% | 72% | 75% | 0.63 | 4.8 | 0 | 2 |
| hybrid | 88% | 82% | 85% | 0.78 | 5.0 | 0 | 23 |
| hybrid+rerank | 88% | 75% | 75% | 0.75 | 3.4 | 0 | 389 |

**Final-context recall by question type (hybrid+rerank):**

| Type | Recall | MRR |
|---|---|---|
| simple | 80% | 0.80 |
| exact_id | 67% | 0.67 |
| rule_exception | 33% | 0.33 |
| vague | 100% | 1.00 |
| multilingual | 100% | 1.00 |
| ambiguous | 100% | 1.00 |
| escalation | 50% | 0.50 |
| manual | 100% | 1.00 |

Misses (hybrid+rerank): Q05 (needed FAQ-48, got hp-laptop-user-guide p.11-0 hp-laptop-user-guide p.62-4 hp-laptop-user-guide p.3-0), Q07 (needed T-0109, got T-0111 T-0115 T-0026), Q09 (needed FAQ-17|FAQ-18, got lenovo-thinkpad-t14 p.42-1 lenovo-thinkpad-t14 p.22-0 FAQ-04), Q10 (needed FAQ-19|FAQ-17, got FAQ-22 hp-laptop-user-guide p.2-5 lenovo-thinkpad-t14 p.68-6), Q19 (needed FAQ-20, got hp-laptop-user-guide p.2-5 FAQ-06 FAQ-35)

Rows: `retrieval_20261217-1752.csv`
