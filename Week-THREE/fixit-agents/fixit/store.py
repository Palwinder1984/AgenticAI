"""Tiny JSON data store for the fictional diary and bookings.

Writes are atomic (write a temp file, then os.replace) so a crash never leaves half a file.
FIXIT_DATA_DIR lets tests point at a temporary copy of the data.
"""
from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data"
_demo_settings: ContextVar[tuple[Path, bool] | None] = ContextVar("fixit_demo", default=None)


def demo_settings() -> tuple[Path, bool] | None:
    """Return the session settings to carry into a graph turn."""
    return _demo_settings.get()


def data_dir() -> Path:
    if settings := _demo_settings.get():
        return settings[0]
    return Path(os.getenv("FIXIT_DATA_DIR", DEFAULT_DIR))


def simulate_booking_timeout() -> bool:
    if settings := _demo_settings.get():
        return settings[1]
    return os.getenv("FIXIT_SIMULATE_TIMEOUT") == "1"


@contextmanager
def demo_data(path: Path, *, simulate_timeout: bool = False):
    """Apply session settings to the current turn without changing process environment."""
    token = _demo_settings.set((path, simulate_timeout))
    try:
        yield
    finally:
        _demo_settings.reset(token)


def load(name: str) -> list[dict]:
    return json.loads((data_dir() / f"{name}.json").read_text(encoding="utf-8"))


def save(name: str, rows: list[dict]) -> None:
    path = data_dir() / f"{name}.json"
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)
    os.replace(tmp, path)
