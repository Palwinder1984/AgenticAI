"""Step 1 of the RAG pipeline: load -> clean -> chunk -> add metadata -> embed -> store.

Run (from Week-TWO/rag-engine):
    uv run python ingest.py                 # full rebuild of the 'support' corpus
    uv run python ingest.py --dry-run       # load + chunk only (no embedding), prints samples
    uv run python ingest.py --upsert        # update changed chunks in place (no rebuild)

Output (data/ is git-ignored):
    data/chroma_<profile>/<corpus>/                    vector store (dense search)
    data/<corpus>_<profile>_chunks.jsonl               every chunk as text + metadata (BM25 is built from this)
    data/<corpus>_<profile>_manifest.json              what was built, with which model, when (for eval runs)

Design v2 (after Week 2 Session 2):
  * audience  = "public" (FAQs, manuals) or "internal" (past tickets). The retriever filters on this
                BEFORE ranking, so a customer can never see internal tickets ("silent ACL leak" fix).
  * updated   = date the source was last changed (stale-index checks, shown with citations).
  * related_ids = a rule's exception partner(s), e.g. FAQ-17 (warranty) <-> FAQ-19 (repeat fault),
                so the reranker can keep the rule AND its exception together.
  * Stable ids (FAQ-08, T-0457) -> `--upsert` overwrites one chunk instead of rebuilding everything.
"""
import argparse
import csv
import json
import re
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

import config

# ---------------------------------------------------------------------------
# 0. Knowledge the documents don't state themselves.
#    Which FAQs complete each other? (a general rule + its exception / sibling)
#    Kept here, not inferred by an LLM, so it is reviewable and deterministic.
# ---------------------------------------------------------------------------
RELATED_GROUPS = [
    ["FAQ-17", "FAQ-18", "FAQ-19", "FAQ-21"],   # warranty: rule, exclusions, repeat fault, manufacturer warranty
    ["FAQ-20", "FAQ-49"],                       # refunds and complaints -> both escalate to the service manager
    ["FAQ-08", "FAQ-09"],                       # screen price: laptop vs phone (ambiguous "screen" questions)
    ["FAQ-10", "FAQ-30"],                       # battery price + battery drain symptoms
    ["FAQ-07", "FAQ-14"],                       # diagnosis fee + free quotes
    ["FAQ-15", "FAQ-38"],                       # onsite price + onsite service
    ["FAQ-13", "FAQ-33", "FAQ-34"],             # data recovery price, data safety, deleted photos
    ["FAQ-28", "FAQ-18"],                       # liquid damage + warranty exclusions
]


# Links related FAQs (rule <-> exception), so search can pull in the partner FAQ too.
def related_map() -> dict[str, list[str]]:
    """FAQ-17 -> ['FAQ-18', 'FAQ-19', 'FAQ-21'] etc. (each group links all its members)."""
    rel: dict[str, set[str]] = {}
    for group in RELATED_GROUPS:
        for faq in group:
            rel.setdefault(faq, set()).update(g for g in group if g != faq)
    return {k: sorted(v) for k, v in rel.items()}


# Gets a file's last-changed date, stored on each chunk to show how fresh it is.
def file_date(path: Path) -> str:
    """Last-modified date of a source file, as YYYY-MM-DD."""
    return datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()


# ---------------------------------------------------------------------------
# 1. LOADERS: one function per source format. Each returns a list of Documents.
#    A Document = page_content (the text) + metadata (labels about the text).
#    Chroma metadata must be flat: str / int / float / bool only (no lists),
#    so lists like related_ids are stored as "FAQ-18,FAQ-19".
# ---------------------------------------------------------------------------

# Reads faqs.md: one chunk per FAQ (question + answer kept together).
def load_faqs(path: Path) -> list[Document]:
    """One chunk per FAQ: the question and its answer stay together (structural chunking)."""
    text = path.read_text(encoding="utf-8")
    updated = file_date(path)
    related = related_map()
    docs, section = [], ""
    # Split the file before every '## ' (section) or '### ' (question) heading.
    for block in re.split(r"\n(?=#{2,3} )", text):
        if block.startswith("## "):
            section = block.splitlines()[0][3:].strip()
        elif block.startswith("### FAQ-"):
            heading, _, answer = block.partition("\n")
            faq_id, _, question = heading[4:].partition(":")        # "FAQ-08", " How much is ..."
            faq_id, question = faq_id.strip(), question.strip()
            docs.append(Document(
                page_content=f"Q: {question}\nA: {answer.strip()}",
                metadata={
                    "doc_id": faq_id, "doc_type": "faq", "audience": "public",
                    "title": question, "section": section,
                    "related_ids": ",".join(related.get(faq_id, [])),
                    "language": "en", "updated": updated, "source": path.name,
                },
            ))
    return docs


# Reads tickets.csv: one chunk per past ticket, marked internal (staff only).
def load_tickets(path: Path) -> list[Document]:
    """One chunk per past support ticket (internal: staff only).

    Cleaning rules:
      * skip tickets with no resolution: an unresolved ticket teaches the bot nothing
      * normalise whitespace in device names ("HP  Pavilion 15" -> "HP Pavilion 15")
    """
    docs = []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row["resolution"].strip():
                continue
            device = " ".join(row["device"].split())
            content = (
                f"Ticket {row['ticket_id']} | {device} | {row['category']}\n"
                f"Problem: {row['problem']}\n"
                f"Resolution: {row['resolution']}\n"
                f"Price: ${row['price_aud']} | Status: {row['status']} | "
                f"Turnaround: {row['turnaround_days']} days"
            )
            docs.append(Document(
                page_content=content,
                metadata={
                    "doc_id": row["ticket_id"], "doc_type": "ticket", "audience": "internal",
                    "title": f"{row['category']}: {row['problem'][:60]}",
                    "category": row["category"], "device": device, "status": row["status"],
                    "language": row["language"], "updated": row["date"], "source": path.name,
                },
            ))
    return docs


# Cleans PDF text (page numbers, extra spaces) before it is chunked.
def clean_manual_text(text: str) -> str:
    """Remove noise that hurts retrieval: page numbers, repeated spaces, blank lines."""
    text = re.sub(r"^\s*(Page\s+)?\d+\s*(of\s+\d+)?\s*$", "", text, flags=re.M | re.I)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# Reads the PDF manuals and cuts them into small chunks, keeping the whole page as parent text.
def load_manuals(folder: Path) -> list[Document]:
    """Optional: PDF device manuals (public). Split into token-sized chunks per embed profile.

    Small-to-big: each chunk also stores its whole page as `parent_text`, so retrieval can
    rank the small chunk but send the model the fuller page ("chunk too narrow" fix).
    """
    pdfs = sorted(folder.glob("*.pdf")) if folder.exists() else []
    if not pdfs:
        return []
    from langchain_community.document_loaders import PyPDFLoader

    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=config.CHUNK_TOKENS,
        chunk_overlap=config.CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " "],   # paragraphs first, then lines, then sentences
    )
    docs = []
    for pdf in pdfs:
        updated = file_date(pdf)
        pages = PyPDFLoader(str(pdf)).load()       # one Document per page
        for p in pages:
            p.page_content = clean_manual_text(p.page_content)
        pages = [p for p in pages if len(p.page_content) > 80]   # drop near-empty pages
        for page_doc in pages:
            page_no = page_doc.metadata.get("page", 0) + 1
            pieces = [c for c in splitter.split_documents([page_doc])
                      if len(c.page_content.strip()) >= 40]   # cleaning: drop heading-only scraps
            for i, chunk in enumerate(pieces):
                chunk.metadata = {
                    "doc_id": f"{pdf.stem} p.{page_no}-{i}", "doc_type": "manual",
                    "audience": "public", "title": f"{pdf.stem} page {page_no}",
                    "page": page_no, "parent_text": page_doc.page_content[:4000],
                    "language": "en", "updated": updated, "source": pdf.name,
                }
                docs.append(chunk)
    return docs


# ---------------------------------------------------------------------------
# 2. BUILD: collect all chunks, check them, save them, embed them into Chroma.
# ---------------------------------------------------------------------------

# Loads FAQs + tickets + manuals into one list of chunks.
def load_corpus(name: str) -> list[Document]:
    base = config.CORPORA_DIR / name
    docs = []
    if (base / "faqs.md").exists():
        docs += load_faqs(base / "faqs.md")
    if (base / "tickets.csv").exists():
        docs += load_tickets(base / "tickets.csv")
    docs += load_manuals(base / "manuals")
    return docs


# Safety check before saving: duplicate ids, wrong labels, empty chunks, broken links.
def validate(docs: list[Document]) -> None:
    """Fail fast on data problems that would silently break retrieval or citations."""
    ids = [d.metadata["doc_id"] for d in docs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Duplicate doc_ids (citations would be ambiguous): {sorted(dupes)[:5]}")
    for d in docs:
        if d.metadata.get("audience") not in {"public", "internal"}:
            raise ValueError(f"{d.metadata['doc_id']}: audience must be public/internal")
        if len(d.page_content.strip()) < 20:
            raise ValueError(f"{d.metadata['doc_id']}: chunk is (almost) empty")
    known = set(ids)
    for d in docs:
        for rid in filter(None, d.metadata.get("related_ids", "").split(",")):
            if rid not in known:
                raise ValueError(f"{d.metadata['doc_id']}: related id {rid} does not exist")


# Saves every chunk to a .jsonl file (the keyword search, BM25, is built from it).
def save_chunks(docs: list[Document], name: str) -> Path:
    """Keep a plain copy of every chunk: BM25 (keyword search) is built from this file."""
    config.DATA_DIR.mkdir(exist_ok=True)
    out = config.DATA_DIR / f"{name}_{config.EMBED_MODEL}_chunks.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps({"text": d.page_content, "metadata": d.metadata},
                               ensure_ascii=False) + "\n")
    return out


# Gets the current git commit id, so we know which code built the index.
def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, cwd=config.ROOT, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


# Writes a small report of what was built, when, and with which model.
def save_manifest(docs: list[Document], name: str, counts: dict) -> Path:
    """Record exactly what was built, so every eval result can say which index it used."""
    out = config.DATA_DIR / f"{name}_{config.EMBED_MODEL}_manifest.json"
    out.write_text(json.dumps({
        "corpus": name,
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "embed_profile": config.EMBED_MODEL,
        "embed_model": config.EMBED_MODEL_NAME,
        "manual_chunk_tokens": config.CHUNK_TOKENS,
        "manual_chunk_overlap": config.CHUNK_OVERLAP,
        "chunks_total": len(docs),
        "chunks_by_type": counts,
        "chunks_by_audience": {a: sum(d.metadata["audience"] == a for d in docs)
                               for a in ("public", "internal")},
        "git_commit": git_commit(),
    }, indent=2), encoding="utf-8")
    return out


# Embeds the chunks and stores them in Chroma (the vector database).
def build_vector_store(docs: list[Document], name: str, upsert: bool = False):
    """Full rebuild (default) or in-place upsert by stable id (--upsert)."""
    from langchain_chroma import Chroma

    persist = config.CHROMA_DIR / name
    if persist.exists() and not upsert:
        shutil.rmtree(persist)   # rebuild from scratch so a re-run never duplicates chunks
    store = Chroma(
        collection_name=name,
        embedding_function=config.get_embeddings(),
        persist_directory=str(persist),
        collection_metadata={"hnsw:space": "cosine"},   # cosine distance: 0 = identical
    )
    ids = [d.metadata["doc_id"] for d in docs]
    # langchain-chroma's add_documents calls Chroma's upsert: same id -> overwritten, not duplicated
    for start in range(0, len(docs), 64):                # batches keep memory use small
        store.add_documents(docs[start:start + 64], ids=ids[start:start + 64])
    if upsert:   # remove chunks whose source line was deleted
        stale = set(store.get(include=[])["ids"]) - set(ids)
        if stale:
            store.delete(ids=sorted(stale))
            print(f"Removed {len(stale)} stale chunks: {sorted(stale)[:5]}")
    return store


# Entry point: reads the command options and runs load -> check -> save -> embed.
def main():
    parser = argparse.ArgumentParser(description="Ingest a corpus into the RAG store")
    parser.add_argument("--corpus", default="support", help="folder name under corpora/")
    parser.add_argument("--dry-run", action="store_true", help="load + chunk only, no embedding")
    parser.add_argument("--upsert", action="store_true", help="update in place instead of rebuilding")
    args = parser.parse_args()

    docs = load_corpus(args.corpus)
    validate(docs)
    counts: dict[str, int] = {}
    for d in docs:
        counts[d.metadata["doc_type"]] = counts.get(d.metadata["doc_type"], 0) + 1
    print(f"Loaded {len(docs)} chunks from '{args.corpus}': {counts}")
    print(f"Saved chunks   -> {save_chunks(docs, args.corpus)}")

    if args.dry_run:
        for doc_id in ("FAQ-17", "T-0088"):
            d = next((x for x in docs if x.metadata["doc_id"] == doc_id), None)
            if d:
                print(f"\n--- {doc_id} ---\n{d.page_content}\nmetadata: {d.metadata}")
        return

    print(f"Embedding with {config.EMBED_MODEL} = {config.EMBED_MODEL_NAME} "
          f"(first run downloads the model)")
    store = build_vector_store(docs, args.corpus, upsert=args.upsert)
    print(f"Vector store   -> {store._collection.count()} vectors in {config.CHROMA_DIR / args.corpus}")
    print(f"Manifest       -> {save_manifest(docs, args.corpus, counts)}")

    # Smoke test: the same question as a customer (public only) and as staff (everything)
    question = "laptop fan is noisy and very hot"
    for label, where in (("customer", {"audience": "public"}), ("staff", None)):
        hits = store.similarity_search_with_score(question, k=3, filter=where)
        print(f"\n{label:8s} | {question!r}")
        for doc, dist in hits:
            print(f"   [{doc.metadata['doc_id']:7s}] dist={dist:.3f}  {doc.metadata['title'][:60]}")


if __name__ == "__main__":
    main()
