"""Run live FixIt cases, including an approved booking on temporary data."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fixit import graph, store, tools  # noqa: E402

SMOKE_DATE = "2026-12-29"

QUESTIONS = [
    ("support", "What are FixIt's opening hours?"),
    ("quote", "How much is a laptop battery replacement?"),
    ("booking", f"Which drop-off slots are available from {SMOKE_DATE}?"),
    ("handoff", "I'd like a refund for my repair."),
    ("fallback", "Who discovered Neptune?"),
]


def show(answer: dict) -> None:
    print(json.dumps(answer, ensure_ascii=True, indent=2), flush=True)


def verify_booking(thread_id: str, data_dir: Path) -> None:
    question = "Book the first one for Test User 0400 999 000, Dell Latitude battery."
    print(f"\n{question}", flush=True)
    before = store.load("bookings")
    pending = graph.ask(question, thread_id=thread_id)
    show(pending)
    if pending["status"] != "needs_approval" or store.load("bookings") != before:
        raise RuntimeError("Expected an approval pause before any write.")
    if store.data_dir() != data_dir:
        raise RuntimeError("Booking smoke must use temporary data.")
    first = tools.find_free_slots(date_from=SMOKE_DATE, limit=1)["slots"][0]["slot_id"]
    if pending["summary"]["slot_id"] != first:
        raise RuntimeError("The booking proposal did not select the first available slot.")
    print("\nApproving the test booking.", flush=True)
    result = graph.resume(thread_id, "approve")
    show(result)
    after = store.load("bookings")
    if len(after) != len(before) + 1 or after[-1]["ref"] not in result["reply"]:
        raise RuntimeError("Expected exactly one new booking and its reference in the reply.")
    if after[-1]["slot_id"] != pending["summary"]["slot_id"]:
        raise RuntimeError("The booked slot differs from the approved slot.")


def run_cases(data_dir: Path) -> int:
    failures = 0
    for expected, question in QUESTIONS:
        print(f"\n{question} (expected route: {expected})", flush=True)
        try:
            answer = graph.ask(question)
            show(answer)
            if answer["route"] != expected or (
                expected != "handoff" and answer["router_model_used"] is None
            ):
                failures += 1
            elif expected == "booking":
                verify_booking(answer["thread_id"], data_dir)
        except Exception as error:
            print(f"Smoke question failed ({type(error).__name__}).")
            failures += 1
            continue
    return int(failures > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warm-support", action="store_true", help=argparse.SUPPRESS)
    parser.parse_args()
    print("Warming up the support retriever before timed turns.", flush=True)
    tools.warm_support_retrieval()

    with TemporaryDirectory(prefix="fixit-smoke-") as directory:
        data_dir = Path(directory)
        for name in ("slots.json", "bookings.json"):
            shutil.copyfile(store.DEFAULT_DIR / name, data_dir / name)
        os.environ["FIXIT_DATA_DIR"] = directory
        graph._GRAPH = graph.build_graph(checkpoint_path=data_dir / "checkpoints.sqlite")
        try:
            return run_cases(data_dir)
        finally:
            graph._WORKERS.shutdown(wait=True)
            graph._GRAPH.checkpointer.conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
