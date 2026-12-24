"""Model configuration shared by the FixIt router and specialists."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
OPENAI_MODEL = "gpt-4o-mini"
OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENROUTER_MODEL = "openai/gpt-4o-mini"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def load_model_env() -> None:
    load_dotenv(ROOT_ENV, override=True)


def openai_model(model: str = OPENAI_MODEL, **options) -> ChatOpenAI:
    """Build an OpenAI client after loading the model environment."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is missing from the root .env")
    return ChatOpenAI(
        model=model, api_key=key, base_url=OPENAI_BASE_URL, temperature=0, **options
    )


def specialist_model() -> ChatOpenAI:
    load_model_env()
    provider = os.getenv("FIXIT_LLM_PROVIDER", "").strip().lower() or "openai"
    model = os.getenv("FIXIT_LLM_MODEL", "").strip() or OPENAI_MODEL
    if provider == "openai":
        return openai_model(model)
    if provider != "openrouter":
        raise ValueError("FIXIT_LLM_PROVIDER must be 'openai' or 'openrouter'")
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is missing from the root .env")
    return ChatOpenAI(
        model=OPENROUTER_MODEL if model == OPENAI_MODEL else model,
        api_key=key, base_url=OPENROUTER_BASE_URL, temperature=0,
    )
