# FixIt RAG evaluation, 20261217-1434

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 · llm=openrouter:openai/gpt-4o-mini · prompt_version=v1 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-16T17:38:54 · index_commit=a5810dd

## Stage 2: generation and behaviour (did we use the evidence well?)

| Metric | Result | Target |
|---|---|---|
| Correct behaviour (answer / clarify / hand-off / escalate), all 20 | 80% | — |
| Correctness (LLM judge), answered + clarified | 77% | ≥ 85% |
| Groundedness / faithfulness | 100% | ≥ 90% |
| Completeness (conditions and exceptions) | 69% | ≥ 85% |
| Relevance | 100% | — |
| Required evidence cited (answered) | 91% | — |
| Key fact present (deterministic check) | 100% | — |
| **First-contact resolution** (answerable answered correctly, no escalation) | 60% | ≥ 80% |
| Answer coverage (answerable that got an answer) | 73% | ≥ 85% |
| Correct abstain / clarify / escalate (5 non-answerable) | 100% | 100% |
| Internal-ticket leaks in customer mode | 0 | 0 |
| Latency median / p95 | 4.0 s / 5.9 s | median < 6 s |
| LLM calls / tokens per question (avg) | 2.6 / 1437 | ≤ 4 calls |
| Questions that used the corrective rewrite | 6 | — |

**Failures:**

- Q01 (simple): end_state=answered, correct=0, grounded=1. The reply does not provide the complete opening hours for Saturday.
- Q08 (exact_id): end_state=handoff_no_evidence, correct=None, grounded=None. 
- Q09 (rule_exception): end_state=handoff_no_evidence, correct=None, grounded=None. 
- Q10 (rule_exception): end_state=escalated_policy, correct=None, grounded=None. 
- Q14 (multilingual): end_state=clarified, correct=0, grounded=1. The reply accurately provides the price for phone battery replacement and cites the correct evidence.
- Q15 (multilingual): end_state=answered, correct=0, grounded=1. The reply does not match the expected ticket references and lacks specific past ticket information.

Rows: `generation_20261217-1434.csv`
