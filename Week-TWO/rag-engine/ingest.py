"""Step 1 of the RAG pipeline: load -> clean -> chunk -> embed -> store.

Run:   uv run python ingest.py --corpus support
Output:
  data/chroma/            vector store (dense search)
  data/<corpus>_<embed_model>_chunks.jsonl  every chunk as text + metadata (used later for BM25)
"""
import argparse
import csv
import json
import re
import shutil
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

import config


# ---------------------------------------------------------------------------
# 1. LOADERS: one function per source format. Each returns a list of Documents.
#    A Document = page_content (the text) + metadata (where it came from).
#    The metadata is what lets the bot cite [FAQ-12] or [Ticket T-0457].
# ---------------------------------------------------------------------------

def load_faqs(path: Path) -> list[Document]:
    """One chunk per FAQ: the question and its answer stay together."""
    text = path.read_text(encoding="utf-8")
    docs, section = [], ""
    # Split the file at every '## ' (section) or '### FAQ-' (question) heading.
    for block in re.split(r"\n(?=#{2,3} )", text):
        if block.startswith("## "):
            section = block.splitlines()[0][3:].strip()
        elif block.startswith("### FAQ-"):
            heading, _, answer = block.partition("\n")
            faq_id, _, question = heading[4:].partition(":")
            docs.append(Document(
                page_content=f"Q: {question.strip()}\nA: {answer.strip()}",
                metadata={"doc_id": faq_id.strip(), "doc_type": "faq",
                          "section": section, "source": path.name},
            ))
    return docs


def load_tickets(path: Path) -> list[Document]:
    """One chunk per past support ticket. Tickets with no resolution are skipped."""
    docs = []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row["resolution"].strip():
                continue  # cleaning rule: an unresolved ticket teaches the bot nothing
            content = (
                f"Ticket {row['ticket_id']} | {row['device']} | {row['category']}\n"
                f"Problem: {row['problem']}\n"
                f"Resolution: {row['resolution']}\n"
                f"Price: ${row['price_aud']} | Status: {row['status']}"
            )
            docs.append(Document(
                page_content=content,
                metadata={"doc_id": row["ticket_id"], "doc_type": "ticket",
                          "category": row["category"], "device": row["device"],
                          "language": row["language"], "date": row["date"],
                          "source": path.name},
            ))
    return docs


def clean_manual_text(text: str) -> str:
    """Remove noise that hurts retrieval: page numbers, repeated spaces, blank lines."""
    text = re.sub(r"^\s*(Page\s+)?\d+\s*(of\s+\d+)?\s*$", "", text, flags=re.M | re.I)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_manuals(folder: Path) -> list[Document]:
    """PDF manuals are long, so they are split into ~500-token chunks."""
    if not folder.exists():
        return []
    from langchain_community.document_loaders import PyPDFLoader

    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=config.CHUNK_TOKENS,
        chunk_overlap=config.CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " "],  # paragraphs first, then lines, then sentences
    )
    docs = []
    for pdf in sorted(folder.glob("*.pdf")):
        pages = PyPDFLoader(str(pdf)).load()          # one Document per page
        for p in pages:
            p.page_content = clean_manual_text(p.page_content)
        pages = [p for p in pages if len(p.page_content) > 80]  # drop near-empty pages
        for i, chunk in enumerate(splitter.split_documents(pages)):
            page = chunk.metadata.get("page", 0) + 1
            chunk.metadata = {"doc_id": f"{pdf.stem} p.{page}-{i}", "doc_type": "manual",
                              "page": page, "source": pdf.name}
            docs.append(chunk)
    return docs


# ---------------------------------------------------------------------------
# 2. BUILD: collect all chunks, save them, embed them into Chroma.
# ---------------------------------------------------------------------------

def load_corpus(name: str) -> list[Document]:
    base = config.CORPORA_DIR / name
    docs = []
    if (base / "faqs.md").exists():
        docs += load_faqs(base / "faqs.md")
    if (base / "tickets.csv").exists():
        docs += load_tickets(base / "tickets.csv")
    docs += load_manuals(base / "manuals")
    return docs


def save_chunks(docs: list[Document], name: str) -> Path:
    """Keep a plain copy of every chunk: BM25 (keyword search) is built from this file."""
    config.DATA_DIR.mkdir(exist_ok=True)
    out = config.DATA_DIR / f"{name}_{config.EMBED_MODEL}_chunks.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps({"text": d.page_content, "metadata": d.metadata},
                               ensure_ascii=False) + "\n")
    return out


def build_vector_store(docs: list[Document], name: str):
    from langchain_chroma import Chroma

    persist = config.CHROMA_DIR / name
    if persist.exists():
        shutil.rmtree(persist)  # rebuild from scratch so re-runs never duplicate chunks
    return Chroma.from_documents(
        documents=docs,
        embedding=config.get_embeddings(),
        collection_name=name,
        persist_directory=str(persist),
        ids=[d.metadata["doc_id"] for d in docs],   # stable ids = easy citations
        collection_metadata={"hnsw:space": "cosine"},
    )


def main():
    parser = argparse.ArgumentParser(description="Ingest a corpus into the RAG store")
    parser.add_argument("--corpus", default="support", help="folder name under corpora/")
    parser.add_argument("--dry-run", action="store_true", help="load and chunk only, no embedding")
    args = parser.parse_args()

    docs = load_corpus(args.corpus)
    counts = {}
    for d in docs:
        counts[d.metadata["doc_type"]] = counts.get(d.metadata["doc_type"], 0) + 1
    print(f"Loaded {len(docs)} chunks from '{args.corpus}': {counts}")
    print(f"Saved chunks to {save_chunks(docs, args.corpus)}")

    if args.dry_run:
        print("\nSample chunk:\n" + docs[0].page_content)
        return

    print(f"Embedding with: {config.EMBED_MODEL} = {config.EMBED_MODEL_NAME} | manual chunks {config.CHUNK_TOKENS}/{config.CHUNK_OVERLAP} tokens (first run downloads the model)")
    store = build_vector_store(docs, args.corpus)
    print(f"Vector store ready: {store._collection.count()} vectors in {config.CHROMA_DIR / args.corpus}")

    # Quick smoke test: one semantic search
    for hit in store.similarity_search("laptop fan is noisy and very hot", k=3):
        print(f"  -> [{hit.metadata['doc_id']}] {hit.page_content[:80]!r}")


if __name__ == "__main__":
    main()
