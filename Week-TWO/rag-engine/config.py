"""Shared settings for the RAG engine (Week 2).

Everything that might change between runs lives here, so the other
files never hard-code paths, model names or chunk sizes.
"""
import os
from pathlib import Path
from typing import TypeVar, cast

from pydantic import BaseModel

from dotenv import load_dotenv

load_dotenv(override=True)

# Quieter Hugging Face output on Windows (no symlink warnings, no progress noise after first download)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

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


# Builds the embedding model (text -> numbers) chosen by EMBED_MODEL in .env.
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



# ---- Retrieval (retrieve.py) ---------------------------------------------
# Multilingual cross-encoder (MS MARCO translated into 14 languages): reads question + chunk
# together. The popular ms-marco-MiniLM-L-6-v2 is English-only and would misjudge hi/pa tickets.
RERANK_MODEL = os.getenv("RERANK_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
# Use the reranker in the live bot? Eval run 2 (17 Dec): hybrid WITHOUT rerank had higher final-context
# recall (82% vs 75%) and MRR (0.78 vs 0.75), and was ~0.4 s faster. It did not earn its cost on this
# corpus, so it is off by default and kept for the ablation in run_evals.py. Set USE_RERANK=true to try.
USE_RERANK = os.getenv("USE_RERANK", "false").lower() == "true"
CANDIDATES_K = int(os.getenv("CANDIDATES_K", 20))   # each retriever returns this many; fused list is cut to this
FINAL_K = int(os.getenv("FINAL_K", 5))              # chunks kept after rerank (fewer, sharper = less "lost in the middle")
RELATED_LIMIT = int(os.getenv("RELATED_LIMIT", 2))  # max extra exception partners added (FAQ-17 -> FAQ-19)
W_DENSE = float(os.getenv("W_DENSE", 0.5))          # RRF weights: raise W_BM25 for ID-heavy questions
W_BM25 = float(os.getenv("W_BM25", 0.5))
# Drop chunks the reranker scores as near-irrelevant (0..1). Fewer, sharper chunks beat
# padding the prompt with noise ("lost in the middle"). Exception partners are still added.
MIN_RERANK_SCORE = float(os.getenv("MIN_RERANK_SCORE", 0.05))
# ...but never below MIN_KEEP chunks. Eval run 1 showed the multilingual reranker gives low absolute
# scores even to correct chunks: an absolute-only floor sent 1.4 chunks on average (often zero) and cut
# final-context recall from 75% (hybrid) to 61%. Sufficiency is judged later by the grade node instead.
MIN_KEEP = int(os.getenv("MIN_KEEP", 3))

# ---- Chat model (used from Wednesday: answer generation) -----------------
# LLM_PROVIDER = openrouter (course credits) | mistral (course credits) | openai
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openrouter")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-4o-mini")   # OpenRouter model id


# Builds the chat model (OpenRouter / Mistral / OpenAI) chosen in .env.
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


T = TypeVar("T", bound=BaseModel)


# Asks the LLM and gets the reply back as the given Pydantic class (e.g. Route, Answer).
# cast() only tells the type checker (Pylance) what comes back; it changes nothing at run time.
def ask_structured(schema: type[T], messages: list, temperature: float = 0) -> T:
    return cast(T, get_llm(temperature).with_structured_output(schema).invoke(messages))
