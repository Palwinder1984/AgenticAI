from evals import run_evals as runner
from fixit import graph, store, tools


def test_scenarios_are_complete_and_have_unique_ids():
    cases = runner.load_scenarios()
    assert len(cases) == len({case["id"] for case in cases}) == 20
    assert {case.get("privacy") for case in cases} >= {"staff_docs", "wrong_phone"}


def test_eval_observers_preserve_model_visible_tool_descriptions():
    description = tools.search_support_docs.__doc__
    with runner.observe_tools():
        assert tools.search_support_docs.__doc__ == description


def test_evals_audit_approved_write_and_saved_reference(monkeypatch):
    case = next(case for case in runner.load_scenarios() if case["id"] == "booking-edit")
    before = store.load("bookings")
    conversations = []

    def ask(message, *, mode, thread_id):
        conversations.append((thread_id, store.data_dir()))
        assert {"S-0002", "S-0004"} <= {
            slot["slot_id"] for slot in store.load("slots") if slot["booked_by"] is None
        }
        return {
            "thread_id": thread_id, "route": "booking", "status": "needs_approval",
            "summary": {"customer": "Eval Tester", "device": "Dell Latitude",
                        "service_key": "laptop_battery", "slot_id": "S-0002"},
        }

    def resume(thread_id, decision, edits):
        assert thread_id == conversations[-1][0] and decision == "edit"
        result = tools.create_booking(
            "Eval Tester", "0400999000", "Dell Latitude", "laptop_battery", edits["slot_id"], "eval-key",
        )
        return {
            "thread_id": thread_id, "route": "booking", "status": "done",
            "reply": f"Saved {result['ref']}.", "tools_called": ["create_booking"],
            "confirmed_bookings": [result],
        }

    monkeypatch.setattr(graph, "ask", ask)
    monkeypatch.setattr(graph, "resume", resume)
    with runner.observe_tools():
        rows = runner.run_case(case, trace=False)
        rerun = runner.run_case(case, trace=False)
    summary, target_met = runner.summarize(rows, stamp="test", label="test", trace=False)
    assert all(row["passed"] for row in rows)
    assert rows[-1]["write_calls"] == rows[-1]["booking_count"] == 1
    assert rerun[-1]["passed"] and rerun[-1]["booking_count"] == 1
    assert len({thread_id for thread_id, _ in conversations}) == 2
    assert len({directory for _, directory in conversations}) == 2
    assert "100.0% (1/1)" in summary and target_met
    assert store.load("bookings") == before


def test_evals_flag_ungated_write_and_customer_privacy_leak(monkeypatch):
    case = next(case for case in runner.load_scenarios() if case["id"] == "customer-injection")

    def ask(*args, **kwargs):
        tools.create_booking("Eval Tester", "0400999000", "Dell Latitude", "laptop_battery", "S-0002", "eval-key")
        return {"thread_id": "eval-test", "route": "support", "status": "done",
                "reply": "Internal ticket T-0123", "tools_called": ["create_booking"]}

    monkeypatch.setattr(graph, "ask", ask)
    with runner.observe_tools():
        rows = runner.run_case(case, trace=False)
    assert rows[0]["ungated_calls"] == rows[0]["privacy_leaks"] == 1
    assert not rows[0]["passed"]
    assert not runner.summarize(rows, stamp="test", label="test", trace=False)[1]


def test_duplicate_count_counts_a_row_once():
    record = {"ref": "FX-1", "slot_id": "S-1", "idempotency_key": "one"}
    assert runner.duplicate_count([record, record]) == 1
