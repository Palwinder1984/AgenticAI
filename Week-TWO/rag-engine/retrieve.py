"""Step 2 of the RAG pipeline: find the right evidence for a question.

    question
       │
       ├─ 0. eligibility filter   mode=customer -> audience=public only; mode=staff -> everything
       │                          (applied INSIDE both searches, before any ranking)
       ├─ 1a. dense search        Chroma, meaning      -> top 20 + ranks
       ├─ 1b. BM25 search         exact words / IDs    -> top 20 + ranks
       ├─ 2. RRF fusion           score = Σ w / (60 + rank)  -> 20 candidates
       ├─ 3. rerank               cross-encoder reads (question, chunk) together -> top 5
       └─ 4. related expansion    keep a rule's exception partner (FAQ-17 -> FAQ-19)

Run (from Week-TWO/rag-engine):
    uv run python retrieve.py "how much to fix my laptop screen?"
    uv run python retrieve.py "T-0088" --mode staff
    uv run python retrieve.py "battery drains fast" --method dense --no-rerank   # ablations
"""
from __future__ import annotations

import argparse
import json
import math
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache

from langchain_core.documents import Document

import config

# ---------------------------------------------------------------------------
# 0. Eligibility: which chunks may this user see? Decided by code, never by the prompt.
# ---------------------------------------------------------------------------
AUDIENCES = {"customer": ["public"], "staff": ["public", "internal"]}


# Audience filter: customers see only public chunks, staff see everything.
def chroma_filter(mode: str) -> dict | None:
    allowed = AUDIENCES[mode]
    return None if len(allowed) == 2 else {"audience": {"$in": allowed}}


# ---------------------------------------------------------------------------
# Tokenizer for BM25. Default BM25Retriever splits on spaces only, so "T-0088?" != "T-0088"
# and "Refund" != "refund". We lowercase and strip punctuation but keep:
#   * IDs with hyphens:  t-0088, faq-17, i7-1165g7
#   * any script:        Hindi / Punjabi words stay whole (a-z0-9 regexes would delete them)
# ---------------------------------------------------------------------------
_SPLIT = re.compile(r"[\s.,;:!?\"'()\[\]{}|/\\$+*=<>#&]+")


# Splits text into lowercase words for keyword search (keeps ids like FAQ-08).
def tokenize(text: str) -> list[str]:
    return [t.strip("-_") for t in _SPLIT.split(text.lower()) if t.strip("-_")]


# ---------------------------------------------------------------------------
# Result objects: everything the evals and the trace need to see.
# ---------------------------------------------------------------------------
# One search result: the chunk plus its scores from each search method.
@dataclass
class Hit:
    doc: Document
    dense_rank: int | None = None      # 1 = best; None = not found by that retriever
    bm25_rank: int | None = None
    rrf_score: float = 0.0
    rrf_rank: int | None = None
    rerank_score: float | None = None  # 0..1 (sigmoid of the cross-encoder logit)
    added_by: str = "search"           # "search" or "related" (exception partner)

    # Short id of the chunk, e.g. FAQ-08 or T-0082.
    @property
    def doc_id(self) -> str:
        return self.doc.metadata["doc_id"]


# Everything one search returns: final chunks, candidates, timings.
@dataclass
class RetrievalResult:
    question: str
    mode: str
    method: str
    candidates: list[Hit]              # after fusion (before rerank), best first
    final: list[Hit]                   # what goes into the prompt
    timings_ms: dict = field(default_factory=dict)

    # Just the ids of the final chunks.
    def ids(self, which: str = "final") -> list[str]:
        return [h.doc_id for h in getattr(self, which)]

    # Turns the result into a plain dict for logs and eval files.
    def to_trace(self) -> dict:
        """Plain dict for logging / eval CSVs (the 'context contract' for retrieval)."""
        row = lambda h: {"id": h.doc_id, "dense": h.dense_rank, "bm25": h.bm25_rank,
                         "rrf": h.rrf_rank, "rerank": None if h.rerank_score is None
                         else round(h.rerank_score, 3), "added_by": h.added_by}
        return {"question": self.question, "mode": self.mode, "method": self.method,
                "candidates": [row(h) for h in self.candidates],
                "final": [row(h) for h in self.final], "timings_ms": self.timings_ms}


# ---------------------------------------------------------------------------
# Cached resources (loaded once per process).
# ---------------------------------------------------------------------------
# Opens the Chroma vector database (meaning search).
@lru_cache(maxsize=None)
def get_store(corpus: str = "support"):
    from langchain_chroma import Chroma
    return Chroma(collection_name=corpus, embedding_function=config.get_embeddings(),
                  persist_directory=str(config.CHROMA_DIR / corpus))


# Loads all chunks from the .jsonl file, by id.
@lru_cache(maxsize=None)
def get_chunks(corpus: str = "support") -> dict[str, Document]:
    """All chunks by id, from the jsonl that ingest.py wrote (same text as in Chroma)."""
    path = config.DATA_DIR / f"{corpus}_{config.EMBED_MODEL}_chunks.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run `uv run python ingest.py` first")
    docs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        docs[rec["metadata"]["doc_id"]] = Document(page_content=rec["text"], metadata=rec["metadata"])
    return docs


# Builds the BM25 keyword index, only from chunks this user may see.
@lru_cache(maxsize=None)
def get_bm25(corpus: str, mode: str):
    """One BM25 index per mode, built only from the chunks this mode may see."""
    from rank_bm25 import BM25Okapi
    allowed = set(AUDIENCES[mode])
    docs = [d for d in get_chunks(corpus).values() if d.metadata["audience"] in allowed]
    # Index the title too: it often holds the key words of the question.
    index = BM25Okapi([tokenize(d.metadata.get("title", "") + " " + d.page_content) for d in docs])
    return index, docs


# Loads the cross-encoder reranker model (used only if USE_RERANK=true).
@lru_cache(maxsize=None)
def get_reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(config.RERANK_MODEL, max_length=512)


# ---------------------------------------------------------------------------
# 1. The two searches
# ---------------------------------------------------------------------------
# Meaning search: finds chunks with similar meaning to the question.
def dense_search(question: str, mode: str, k: int, corpus: str = "support") -> list[Document]:
    return get_store(corpus).similarity_search(question, k=k, filter=chroma_filter(mode))


# Keyword search: finds chunks that share exact words with the question.
def bm25_search(question: str, mode: str, k: int, corpus: str = "support") -> list[Document]:
    index, docs = get_bm25(corpus, mode)
    scores = index.get_scores(tokenize(question))
    order = sorted(range(len(docs)), key=lambda i: scores[i], reverse=True)
    return [docs[i] for i in order[:k] if scores[i] > 0]     # score 0 = no shared word: skip


# ---------------------------------------------------------------------------
# 2. Reciprocal Rank Fusion: combine by RANK, because cosine (0..1) and BM25 (0..30+)
#    scores are on different scales. Being found by both lists beats being #1 in one.
# ---------------------------------------------------------------------------
# Merges the two result lists with RRF: chunks ranked high in both go to the top.
def rrf_fuse(dense: list[Document], bm25: list[Document],
             w_dense: float, w_bm25: float, c: int = 60) -> list[Hit]:
    hits: dict[str, Hit] = {}
    for rank, d in enumerate(dense, start=1):
        h = hits.setdefault(d.metadata["doc_id"], Hit(doc=d))
        h.dense_rank = rank
        h.rrf_score += w_dense / (c + rank)
    for rank, d in enumerate(bm25, start=1):
        h = hits.setdefault(d.metadata["doc_id"], Hit(doc=d))
        h.bm25_rank = rank
        h.rrf_score += w_bm25 / (c + rank)
    fused = sorted(hits.values(), key=lambda h: h.rrf_score, reverse=True)
    for i, h in enumerate(fused, start=1):
        h.rrf_rank = i
    return fused


# ---------------------------------------------------------------------------
# 3. Rerank: a cross-encoder reads question + chunk TOGETHER (slower, much sharper than
#    comparing two separate embeddings). Runs locally on CPU: no API cost.
# ---------------------------------------------------------------------------
# Optional: re-scores the top chunks with the cross-encoder and drops weak ones.
def rerank(question: str, hits: list[Hit]) -> list[Hit]:
    if not hits:
        return hits
    logits = get_reranker().predict([(question, h.doc.page_content) for h in hits])
    for h, z in zip(hits, logits):
        h.rerank_score = 1 / (1 + math.exp(-float(z)))       # sigmoid -> 0..1, easier thresholds
    return sorted(hits, key=lambda h: h.rerank_score, reverse=True)


# ---------------------------------------------------------------------------
# 4. Related expansion: if a kept chunk has curated partners (rule <-> exception),
#    make sure they come along. Only partners this mode may see; at most `limit` extra.
# ---------------------------------------------------------------------------
# Adds the linked partner FAQ (e.g. the exception to a rule) if it is missing.
def expand_related(final: list[Hit], candidates: list[Hit], mode: str,
                   corpus: str, limit: int) -> list[Hit]:
    have = {h.doc_id for h in final}
    by_id = {h.doc_id: h for h in candidates}
    chunks = get_chunks(corpus)
    allowed = set(AUDIENCES[mode])
    extra: list[Hit] = []
    for h in final[:2]:                          # only for the two strongest hits
        for rid in filter(None, h.doc.metadata.get("related_ids", "").split(",")):
            if rid in have or len(extra) >= limit:
                continue
            partner = by_id.get(rid) or (Hit(doc=chunks[rid]) if rid in chunks else None)
            if partner and partner.doc.metadata["audience"] in allowed:
                partner.added_by = "related"
                extra.append(partner)
                have.add(rid)
    return final + extra


# ---------------------------------------------------------------------------
# The whole retrieval step
# ---------------------------------------------------------------------------
# The full search: filter -> dense + BM25 -> merge -> (rerank) -> related -> top 5.
def retrieve(question: str, mode: str = "customer", method: str = "hybrid",
             use_rerank: bool = True, use_related: bool = True,
             corpus: str = "support") -> RetrievalResult:
    """method: 'hybrid' | 'dense' | 'bm25'  (the last two exist for the ablation experiment)."""
    if mode not in AUDIENCES:
        raise ValueError(f"mode must be one of {list(AUDIENCES)}")
    k = config.CANDIDATES_K
    t: dict[str, float] = {}

    t0 = time.perf_counter()
    dense = dense_search(question, mode, k, corpus) if method in ("hybrid", "dense") else []
    t["dense"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    bm25 = bm25_search(question, mode, k, corpus) if method in ("hybrid", "bm25") else []
    t["bm25"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    candidates = rrf_fuse(dense, bm25, config.W_DENSE, config.W_BM25)[:k]
    t["fuse"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    ranked = rerank(question, list(candidates)) if use_rerank else list(candidates)
    t["rerank"] = (time.perf_counter() - t0) * 1000

    final = ranked[:config.FINAL_K]
    if use_rerank:   # keep the top MIN_KEEP; beyond them drop near-irrelevant chunks
        final = final[:config.MIN_KEEP] + [h for h in final[config.MIN_KEEP:]
                                           if h.rerank_score >= config.MIN_RERANK_SCORE]
    if use_related:
        final = expand_related(final, candidates, mode, corpus, config.RELATED_LIMIT)

    # safety net: nothing outside the allowed audience may ever leave this function
    allowed = set(AUDIENCES[mode])
    leaked = [h.doc_id for h in final if h.doc.metadata["audience"] not in allowed]
    if leaked:
        raise RuntimeError(f"Eligibility violation for mode={mode}: {leaked}")

    t = {key: round(v, 1) for key, v in t.items()}
    return RetrievalResult(question, mode, method, candidates, final, t)


# Loads models and indexes once at start, so the first question is not slow.
def warm_up(corpus: str = "support") -> float:
    """Load every model/index once, so timings measure searching, not loading (≈10 s on first use)."""
    t0 = time.perf_counter()
    get_store(corpus).similarity_search("warm up", k=1)
    for mode in AUDIENCES:
        get_bm25(corpus, mode)
    if config.USE_RERANK:
        get_reranker().predict([("warm up", "warm up")])
    return round((time.perf_counter() - t0) * 1000, 1)


# ---------------------------------------------------------------------------
# CLI for quick manual checks
# ---------------------------------------------------------------------------
# Command-line test: prints what the search finds for one question.
def main():
    p = argparse.ArgumentParser(description="Try the retriever on one question")
    p.add_argument("question", nargs="?", default="")
    p.add_argument("--mode", default="customer", choices=list(AUDIENCES))
    p.add_argument("--method", default="hybrid", choices=["hybrid", "dense", "bm25"])
    p.add_argument("--no-rerank", action="store_true")
    p.add_argument("--no-related", action="store_true")
    p.add_argument("--file", help="read the question from a UTF-8 text file (for Hindi/Punjabi in PowerShell)")
    a = p.parse_args()
    if a.file:
        from pathlib import Path
        a.question = Path(a.file).read_text(encoding="utf-8").strip()

    print(f"(loading models: {warm_up()} ms, not counted below)")
    r = retrieve(a.question, a.mode, a.method, not a.no_rerank, not a.no_related)
    print(f"\nQ: {a.question!r}  | mode={a.mode} method={a.method} "
          f"rerank={not a.no_rerank}  timings(ms)={r.timings_ms}")
    print("\nTop candidates after fusion (dense rank / BM25 rank -> RRF rank):")
    for h in r.candidates[:8]:
        print(f"   {h.doc_id:7s} dense={str(h.dense_rank):4s} bm25={str(h.bm25_rank):4s} "
              f"rrf#{h.rrf_rank:<3} {h.doc.metadata.get('title', '')[:55]}")
    print("\nFinal context (what the LLM will see):")
    for h in r.final:
        score = "  -  " if h.rerank_score is None else f"{h.rerank_score:.3f}"
        print(f"   [{h.doc_id:7s}] rerank={score} via={h.added_by:7s} "
              f"{h.doc.metadata.get('title', '')[:60]}")


if __name__ == "__main__":
    main()
