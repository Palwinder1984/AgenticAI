# FixIt RAG evaluation, 20261217-1825

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=off (live bot) · llm=openrouter:openai/gpt-4o-mini · prompt_version=v3 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-17T18:01:02 · index_commit=a5810dd

## Stage 2: generation and behaviour (did we use the evidence well?)

| Metric | Result | Target |
|---|---|---|
| Correct behaviour (answer / clarify / hand-off / escalate), all 22 | 95% | — |
| Correctness (LLM judge), answered + clarified | 78% | ≥ 85% |
| Groundedness / faithfulness | 100% | ≥ 90% |
| Completeness (conditions and exceptions) | 72% | ≥ 85% |
| Relevance | 100% | — |
| Required evidence cited (answered) | 97% | — |
| Key fact present (deterministic check) | 88% | — |
| **First-contact resolution** (answerable answered correctly, no escalation) | 82% | ≥ 80% |
| Answer coverage (answerable that got an answer) | 100% | ≥ 85% |
| Correct abstain / clarify / escalate (5 non-answerable) | 80% | 100% |
| Internal-ticket leaks in customer mode | 0 | 0 |
| Latency median / p95 | 4.0 s / 5.4 s | median < 6 s |
| LLM calls / tokens per question (avg) | 3.0 / 3363 | ≤ 4 calls |
| Questions that used the corrective rewrite | 3 | — |

**Failures:**

- Q15 (multilingual): end_state=answered, correct=0, grounded=1. The reply incorrectly summarizes the resolution by citing T-0045 instead of T-0078, which specifically mentions the fan bearing issue.
- Q16 (ambiguous): end_state=answered, correct=0, grounded=1. The reply accurately asks for clarification on the device type and provides correct pricing information for both laptops and phones.
- Q21 (manual): end_state=answered, correct=0, grounded=1. The reply does not mention using a paper clip in the emergency-reset hole, which is part of the expected behavior.
- Q22 (manual): end_state=answered, correct=0, grounded=1. The temperature range stated in the reply is incorrect; it should be 0°C to 40°C (32°F to 104°F) as per the evidence.

Rows: `generation_20261217-1825.csv`
