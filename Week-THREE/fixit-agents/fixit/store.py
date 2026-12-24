"""Tiny JSON data store for the fictional diary and bookings.

Writes are atomic (write a temp file, then os.replace) so a crash never leaves half a file.
FIXIT_DATA_DIR lets tests point at a temporary copy of the data.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data"


def data_dir() -> Path:
    return Path(os.getenv("FIXIT_DATA_DIR", DEFAULT_DIR))


def load(name: str) -> list[dict]:
    return json.loads((data_dir() / f"{name}.json").read_text(encoding="utf-8"))


def save(name: str, rows: list[dict]) -> None:
    path = data_dir() / f"{name}.json"
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)
    os.replace(tmp, path)
