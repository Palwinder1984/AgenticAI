import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def temp_data(tmp_path, monkeypatch):
    """Every test works on a fresh copy of the data, so tests never change data/."""
    for f in ("slots.json", "bookings.json"):
        shutil.copy(ROOT / "data" / f, tmp_path / f)
    monkeypatch.setenv("FIXIT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FIXIT_SIMULATE_TIMEOUT", raising=False)
    return tmp_path
