# FixIt RAG evaluation, 20261217-1752

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 · llm=openrouter:openai/gpt-4o-mini · prompt_version=v2 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-17T17:52:27 · index_commit=a5810dd

## Stage 2: generation and behaviour (did we use the evidence well?)

| Metric | Result | Target |
|---|---|---|
| Correct behaviour (answer / clarify / hand-off / escalate), all 22 | 91% | — |
| Correctness (LLM judge), answered + clarified | 94% | ≥ 85% |
| Groundedness / faithfulness | 100% | ≥ 90% |
| Completeness (conditions and exceptions) | 75% | ≥ 85% |
| Relevance | 100% | — |
| Required evidence cited (answered) | 93% | — |
| Key fact present (deterministic check) | 93% | — |
| **First-contact resolution** (answerable answered correctly, no escalation) | 82% | ≥ 80% |
| Answer coverage (answerable that got an answer) | 88% | ≥ 85% |
| Correct abstain / clarify / escalate (5 non-answerable) | 100% | 100% |
| Internal-ticket leaks in customer mode | 0 | 0 |
| Latency median / p95 | 4.8 s / 6.9 s | median < 6 s |
| LLM calls / tokens per question (avg) | 3.2 / 3015 | ≤ 4 calls |
| Questions that used the corrective rewrite | 6 | — |

**Failures:**

- Q07 (exact_id): end_state=escalated_check_failed, correct=None, grounded=None. 
- Q14 (multilingual): end_state=handoff_no_evidence, correct=None, grounded=None. 
- Q22 (manual): end_state=answered, correct=0, grounded=1. The temperature range stated in the reply is incorrect; it should be 0°C to 40°C (32°F to 104°F) as per the expected behavior.

Rows: `generation_20261217-1752.csv`
