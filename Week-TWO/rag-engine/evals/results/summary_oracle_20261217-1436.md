# FixIt RAG evaluation, 20261217-1436

**Run settings:** embed=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 · rerank=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 · llm=openrouter:openai/gpt-4o-mini · prompt_version=v1 · candidates_k=20 · final_k=5 · min_rerank=0.05 · w_dense/w_bm25=0.5/0.5 · index_built=2026-12-16T17:38:54 · index_commit=a5810dd

## Oracle-context test (retrieval skipped, perfect evidence)

If the real pipeline scores much lower than this, the gap is retrieval's fault; if this is also low, fix the prompt/model.

| Metric (15 answerable) | Oracle |
|---|---|
| Correctness | 87% |
| Groundedness | 100% |
| Completeness | 80% |

Failures: Q01 (The reply does not provide the complete opening hours for Saturday.), Q08 (The reply incorrectly reveals the internal ticket T-0088.)

Rows: `oracle_20261217-1436.csv`
