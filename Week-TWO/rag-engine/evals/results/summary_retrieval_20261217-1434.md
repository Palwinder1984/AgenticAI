# FixIt RAG evaluation, 20261217-1434

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 · llm=openrouter:openai/gpt-4o-mini · prompt_version=v1 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-16T17:38:54 · index_commit=a5810dd

## Stage 1: retrieval (did we find the right evidence?)
18 questions with labelled evidence. Recall counts evidence *units* (alternatives allowed). Final = what the LLM sees.

| Config | Candidate recall@20 | Final-context recall | Hit@5 | MRR | Avg chunks sent | Eligibility violations | Avg ms |
|---|---|---|---|---|---|---|---|
| dense | 83% | 75% | 78% | 0.67 | 5.0 | 0 | 19 |
| bm25 | 81% | 64% | 67% | 0.64 | 4.8 | 0 | 0 |
| hybrid | 89% | 75% | 78% | 0.74 | 5.0 | 0 | 17 |
| hybrid+rerank | 89% | 61% | 61% | 0.61 | 1.4 | 0 | 269 |

**Final-context recall by question type (hybrid+rerank):**

| Type | Recall | MRR |
|---|---|---|
| simple | 80% | 0.80 |
| exact_id | 33% | 0.33 |
| rule_exception | 33% | 0.33 |
| vague | 50% | 0.50 |
| multilingual | 100% | 1.00 |
| ambiguous | 100% | 1.00 |
| escalation | 50% | 0.50 |

Misses (hybrid+rerank): Q05 (needed FAQ-48, got ), Q07 (needed T-0109, got T-0111), Q08 (needed FAQ-04, got ), Q09 (needed FAQ-17|FAQ-18, got ), Q10 (needed FAQ-19|FAQ-17, got ), Q12 (needed FAQ-22, got ), Q19 (needed FAQ-20, got )

Rows: `retrieval_20261217-1434.csv`
