"""Shared settings for the RAG engine (Week 2).

Everything that might change between runs lives here, so the other
files never hard-code paths, model names or chunk sizes.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

# ---- Paths ---------------------------------------------------------------
ROOT = Path(__file__).parent
CORPORA_DIR = ROOT / "corpora"          # corpora/support, corpora/rules
DATA_DIR = ROOT / "data"                # generated: vector store + chunk files
# ---- Embeddings + chunking: pick a profile in .env -----------------------
# EMBED_MODEL=minilm   free, fast, multilingual, reads max 128 tokens -> small manual chunks
# EMBED_MODEL=bge-m3   free, slower (2.2 GB), multilingual, reads 8k tokens -> big manual chunks
# EMBED_MODEL=openai   text-embedding-3-small via API (needs OPENAI_API_KEY with credit)
# Chunk sizes apply to manuals only; FAQs and tickets are always one chunk each.
EMBED_PROFILES = {
    "minilm": {"model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
               "chunk_tokens": 110, "chunk_overlap": 20},   # fits the 128-token input limit
    "bge-m3": {"model": "BAAI/bge-m3",
               "chunk_tokens": 500, "chunk_overlap": 80},   # 8k-token input, keeps whole procedures
    "openai": {"model": "text-embedding-3-small",
               "chunk_tokens": 500, "chunk_overlap": 80},
}
EMBED_MODEL = os.getenv("EMBED_MODEL", "minilm")
if EMBED_MODEL not in EMBED_PROFILES:
    raise ValueError(f"EMBED_MODEL must be one of {list(EMBED_PROFILES)}, got {EMBED_MODEL!r}")

_profile = EMBED_PROFILES[EMBED_MODEL]
EMBED_MODEL_NAME = _profile["model"]
CHUNK_TOKENS = _profile["chunk_tokens"]
CHUNK_OVERLAP = _profile["chunk_overlap"]

# Each profile gets its own index, so you can build both and compare them.
# (Golden rule: never mix vectors from two embedding models in one index.)
CHROMA_DIR = DATA_DIR / f"chroma_{EMBED_MODEL}"


def get_embeddings():
    """Return the embedding model for the active EMBED_MODEL profile."""
    if EMBED_MODEL == "openai":
        from langchain_openai import OpenAIEmbeddings
        return OpenAIEmbeddings(model=EMBED_MODEL_NAME)

    from langchain_huggingface import HuggingFaceEmbeddings
    # normalize_embeddings=True -> cosine similarity works as expected
    return HuggingFaceEmbeddings(
        model_name=EMBED_MODEL_NAME,
        encode_kwargs={"normalize_embeddings": True},
    )


# ---- Chat model (used from Wednesday: answer generation) -----------------
# LLM_PROVIDER = openrouter (course credits) | mistral (course credits) | openai
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openrouter")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-4o-mini")   # OpenRouter model id


def get_llm(temperature: float = 0):
    """Return the chat model chosen in .env. Same LangChain interface for all providers."""
    from langchain.chat_models import init_chat_model

    if LLM_PROVIDER == "openrouter":
        # OpenRouter speaks the OpenAI API, so we use the OpenAI client with a different URL.
        return init_chat_model(
            model=LLM_MODEL,
            model_provider="openai",
            base_url="https://openrouter.ai/api/v1",
            api_key=os.getenv("OPENROUTER_API_KEY"),
            temperature=temperature,
        )
    if LLM_PROVIDER == "mistral":
        return init_chat_model(model=os.getenv("LLM_MODEL", "mistral-small-latest"),
                               model_provider="mistralai", temperature=temperature)
    return init_chat_model(model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
                           model_provider="openai", temperature=temperature)
