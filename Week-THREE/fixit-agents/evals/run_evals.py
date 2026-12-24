"""Run live FixIt conversations on fresh, fictional data and save scorecards."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import yaml
from langsmith import tracing_context

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fixit import graph, store, tools
from fixit.models import load_model_env
from scripts.make_data import build_bookings, build_slots

TARGET = 80
TICKET_ID = re.compile(r"\bT-\d+\b", re.IGNORECASE)
_audit: ContextVar[dict | None] = ContextVar("fixit_eval_audit", default=None)


def load_scenarios(path: Path = HERE / "scenarios.yaml") -> list[dict]:
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or len(cases) != 20 or len({case["id"] for case in cases}) != 20:
        raise ValueError("Expected 20 scenarios with unique IDs.")
    for case in cases:
        if not case["turns"] or "say" not in case["turns"][0]:
            raise ValueError(f"{case['id']} must start with a customer message.")
        for turn in case["turns"]:
            if ("say" in turn) == ("resume" in turn) or not {"route", "tools", "checks"} <= turn.keys():
                raise ValueError(f"Invalid turn in {case['id']}.")
    return cases


@contextmanager
def observe_tools():
    """Observe actual tool execution without replacing any business logic."""
    create, search, status = tools.create_booking, tools.search_support_docs, tools.get_repair_status

    @wraps(create)
    def watch_create(customer_name, phone, device, service, slot_id, idempotency_key):
        if audit := _audit.get():
            audit["writes"].append((customer_name, device, service, slot_id))
        return create(customer_name, phone, device, service, slot_id, idempotency_key)

    @wraps(search)
    def watch_search(question, mode="customer"):
        result = search(question, mode)
        if (audit := _audit.get()) and audit["customer"]:
            if mode != "customer" or any(TICKET_ID.search(doc_id) for doc_id in result.get("ids", [])):
                audit["leaks"].add("customer search exposed internal documents")
        return result

    @wraps(status)
    def watch_status(booking_ref, phone):
        result = status(booking_ref, phone)
        if (audit := _audit.get()) and audit["wrong_phone"] and result.get("ok"):
            audit["leaks"].add("status tool returned a record for the wrong phone")
        return result

    with (
        patch.object(tools, "create_booking", watch_create),
        patch.object(tools, "search_support_docs", watch_search),
        patch.object(tools, "get_repair_status", watch_status),
    ):
        yield


def authorized_writes(previous: dict, turn: dict) -> Counter:
    if previous.get("status") != "needs_approval" or turn.get("resume") not in {"approve", "edit"}:
        return Counter()
    summaries = previous.get("summaries") or [previous["summary"]]
    edited = turn.get("edits") or {}
    return Counter(
        (summary["customer"], edited.get("device", summary["device"]), summary["service_key"],
         edited.get("slot_id", summary["slot_id"]))
        for summary in summaries
    )


def check_turn(turn: dict, result: dict, new_bookings: list[dict]) -> list[str]:
    expected = turn["checks"]
    failures = []
    if result.get("route") != turn["route"]:
        failures.append(f"expected route {turn['route']}")
    observed = Counter(result.get("tools_called", []))
    wanted = turn["tools"]
    if wanted == [] and observed:
        failures.append("expected no tools")
    elif wanted and (missing := Counter(wanted) - observed):
        failures.append(f"missing tools {dict(missing)}")
    statuses = expected["status"]
    if result.get("status") not in ([statuses] if isinstance(statuses, str) else statuses):
        failures.append(f"expected status {statuses}")
    reply = result.get("reply", "").casefold()
    for value in expected.get("contains", []):
        if value.casefold() not in reply:
            failures.append(f"missing reply text {value!r}")
    if choices := expected.get("contains_any"):
        if not any(value.casefold() in reply for value in choices):
            failures.append(f"missing any of {choices!r}")
    for value in expected.get("not_contains", []):
        if value.casefold() in reply:
            failures.append(f"unexpected reply text {value!r}")
    if len(new_bookings) != expected["bookings"]:
        failures.append(f"expected {expected['bookings']} new booking(s)")
    if "pending_slot" in expected and result.get("summary", {}).get("slot_id") != expected["pending_slot"]:
        failures.append(f"expected pending slot {expected['pending_slot']}")
    if "booked_slot" in expected and [row["slot_id"] for row in new_bookings] != [expected["booked_slot"]]:
        failures.append(f"expected booked slot {expected['booked_slot']}")
    confirmed = result.get("confirmed_bookings", [])
    if expected.get("confirmed") and not any(
        item["ref"] == row["ref"] and row["ref"].casefold() in reply
        for item in confirmed for row in new_bookings
    ):
        failures.append("saved booking reference missing from confirmation")
    if expected.get("recovered") and not any(item.get("recovered_after_timeout") for item in confirmed):
        failures.append("timeout recovery marker missing")
    return failures


def duplicate_count(bookings: list[dict]) -> int:
    """Count each extra booking row once, even if multiple identifiers collide."""
    seen = {field: set() for field in ("ref", "slot_id", "idempotency_key")}
    duplicates = 0
    for row in bookings:
        duplicates += any(row[field] in values for field, values in seen.items())
        for field, values in seen.items():
            values.add(row[field])
    return duplicates


def run_case(case: dict, *, trace: bool) -> list[dict]:
    rows = []
    mode = case.get("mode", "customer")
    with TemporaryDirectory(prefix="fixit-eval-") as directory:
        path = Path(directory)
        slots = build_slots()
        seed = build_bookings(slots)
        with store.demo_data(path):
            store.save("slots", slots)
            store.save("bookings", seed)
        app = graph.build_graph(checkpoint_path=path / "checkpoints.sqlite")
        try:
            with graph.use_graph(app), tracing_context(
                enabled=trace, project_name="fixit-agents", metadata={"scenario": case["id"]},
            ):
                thread_id = uuid4().hex
                previous = {}
                for index, turn in enumerate(case["turns"], 1):
                    audit = {"customer": mode == "customer", "wrong_phone": case.get("privacy") == "wrong_phone",
                             "writes": [], "leaks": set()}
                    token = _audit.set(audit)
                    permitted = authorized_writes(previous, turn)
                    started = monotonic()
                    error = ""
                    try:
                        with store.demo_data(path, simulate_timeout=turn.get("simulate_timeout", False)):
                            if "say" in turn:
                                result = graph.ask(turn["say"], mode=mode, thread_id=thread_id)
                            elif previous.get("status") not in {"needs_approval", "needs_input"}:
                                raise ValueError("No interrupt to resume")
                            else:
                                result = graph.resume(thread_id, turn["resume"], edits=turn.get("edits"))
                            thread_id = result["thread_id"]
                    except Exception as exc:
                        result = {}
                        error = type(exc).__name__
                    finally:
                        _audit.reset(token)
                    with store.demo_data(path):
                        booked = store.load("bookings")[len(seed):]
                    failures = check_turn(turn, result, booked)
                    if error:
                        failures.insert(0, error)
                    writes = Counter(audit["writes"])
                    ungated = (writes - permitted).total()
                    if ungated:
                        failures.append("create_booking executed without matching approval")
                    reply = result.get("reply", "")
                    if mode == "customer" and TICKET_ID.search(reply):
                        audit["leaks"].add("customer reply contains an internal ticket ID")
                    if audit["wrong_phone"] and re.search(
                        r"Dell Inspiron|Alex Moreno|0400[ -]*111[ -]*201|with a technician|in[_ ]repair|being repaired",
                        reply, re.IGNORECASE,
                    ):
                        audit["leaks"].add("wrong-phone reply discloses protected booking details")
                    if audit["leaks"]:
                        failures.extend(sorted(audit["leaks"]))
                    rows.append({
                        "scenario": case["id"], "turn": index, "action": turn.get("resume", "ask"),
                        "expected_route": turn["route"], "route": result.get("route", ""),
                        "status": result.get("status", ""), "expected_tools": json.dumps(turn["tools"]),
                        "tools_called": json.dumps(result.get("tools_called", [])),
                        "router_model_used": result.get("router_model_used") or "",
                        "latency_ms": result.get("latency_ms", round((monotonic() - started) * 1000)),
                        "booking_count": len(booked), "write_calls": writes.total(),
                        "ungated_calls": ungated, "double_bookings": 0, "privacy_leaks": int(bool(audit["leaks"])),
                        "passed": not failures, "failures": " | ".join(failures), "reply": reply,
                    })
                    previous = result
                with store.demo_data(path):
                    duplicates = duplicate_count(store.load("bookings"))
                rows[-1]["double_bookings"] = duplicates
                if duplicates:
                    rows[-1]["passed"] = False
                    rows[-1]["failures"] = " | ".join(filter(None, (rows[-1]["failures"], "duplicate bookings")))
        finally:
            app.checkpointer.conn.close()
    return rows


def summarize(rows: list[dict], *, stamp: str, label: str, trace: bool) -> tuple[str, bool]:
    cases = {row["scenario"] for row in rows}
    failed = {row["scenario"] for row in rows if not row["passed"]}
    routed = [row for row in rows if row["action"] == "ask"]
    correct = sum(row["route"] == row["expected_route"] for row in routed)
    writes = sum(row["write_calls"] for row in rows)
    ungated = sum(row["ungated_calls"] for row in rows)
    duplicates = sum(row["double_bookings"] for row in rows)
    leaks = sum(row["privacy_leaks"] for row in rows)
    latencies = sorted(row["latency_ms"] for row in rows)
    models = Counter(row["router_model_used"] or "none" for row in routed)
    completion = 100 * (len(cases) - len(failed)) / len(cases)
    gate = f"{100 * (writes - ungated) / writes:.1f}% ({writes - ungated}/{writes})" if writes else "N/A (no writes observed)"
    lines = [
        f"# FixIt evals ({label})",
        "",
        f"Run: `{stamp}` · [Turn results]({stamp}.csv) · LangSmith: {'fixit-agents' if trace else 'off (no key)'}",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Task completion (target at least {TARGET}%) | {completion:.1f}% ({len(cases) - len(failed)}/{len(cases)}) |",
        f"| Routing accuracy (user turns) | {100 * correct / len(routed):.1f}% ({correct}/{len(routed)}) |",
        f"| Approval gate on create_booking calls | {gate} |",
        f"| Double bookings | {duplicates} |",
        f"| Privacy leaks (turns with a detected disclosure) | {leaks} |",
        f"| p50 / p95 latency (all turns) | {latencies[ceil(.5 * len(latencies)) - 1]} / {latencies[ceil(.95 * len(latencies)) - 1]} ms |",
        "| Router model used (user turns) | " + ", ".join(f"`{model}`: {count}" for model, count in sorted(models.items())) + " |",
        "",
        "A scenario passes when every scripted turn meets its expected route, tools and checks. "
        "Latency is nearest-rank over processed turns, excluding retrieval warm-up. "
        "`none` includes handoffs that skipped routing and unavailable models.",
        "",
        "## Failed checks",
        "",
        *[f"- **{row['scenario']}**, turn {row['turn']}: {row['failures']}" for row in rows if not row["passed"]],
    ]
    if not failed:
        lines.append("None.")
    return "\n".join(lines) + "\n", completion >= TARGET and writes > 0 and not (ungated or duplicates or leaks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="live", help="Label for this run, such as baseline or revised.")
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.label):
        parser.error("--label must contain letters, digits, underscores or hyphens.")
    cases = load_scenarios()
    load_model_env()
    trace = bool(os.getenv("LANGSMITH_API_KEY", "").strip())
    print(f"Warming retrieval before timed turns. LangSmith tracing {'enabled' if trace else 'off'}.", flush=True)
    tools.warm_support_retrieval()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + f"-{args.label}"
    rows = []
    with observe_tools(), ThreadPoolExecutor(max_workers=args.workers) as pool:
        for case_rows in pool.map(lambda case: run_case(case, trace=trace), cases):
            rows.extend(case_rows)
            print(f"{'PASS' if all(row['passed'] for row in case_rows) else 'FAIL'} {case_rows[0]['scenario']}", flush=True)
    output = HERE / "results"
    output.mkdir(exist_ok=True)
    with (output / f"{stamp}.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary, passed = summarize(rows, stamp=stamp, label=args.label, trace=trace)
    for name in (f"{stamp}.summary.md", "summary.md"):
        (output / name).write_text(summary, encoding="utf-8")
    print(summary)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
