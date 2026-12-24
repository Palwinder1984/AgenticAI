from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from fixit import agents, graph, store, tools

APP = Path(__file__).resolve().parents[1] / "app.py"


def answer(thread_id, reply, *, status="done", route="booking", **fields):
    return {
        "status": status, "thread_id": thread_id, "reply": reply, "route": route,
        "router_model_used": "openai:test", "latency_ms": 15, "tools_called": [],
        **fields,
    }


def button(app, label):
    return next(item for item in app.button if item.label == label)


@pytest.fixture
def ui(monkeypatch):
    warm = Mock()
    monkeypatch.setattr(tools, "warm_support_retrieval", warm)
    app = AppTest.from_file(str(APP)).run()
    assert not app.exception
    yield app, warm
    app.session_state.demo.close()


def test_chat_mode_and_new_conversation(ui, monkeypatch):
    app, warm = ui
    ask = Mock(side_effect=lambda message, mode, thread_id: answer(
        thread_id, "From $139 AUD incl. GST [FAQ-10].", route="quote",
    ))
    monkeypatch.setattr(graph, "ask", ask)
    old_thread = app.session_state.thread_id
    button(app, "How much is a laptop battery replacement?").click().run()

    ask.assert_called_once_with("How much is a laptop battery replacement?", mode="customer", thread_id=old_thread)
    assert len(app.chat_message) == 2
    assert any("Router model: openai:test" in item.value for item in app.caption)
    assert any("FAQ-10</span>" in item.proto.body for item in app.get("html"))
    assert not app.toggle
    assert not app.exception

    app.radio[0].set_value("staff").run()
    staff_thread = app.session_state.thread_id
    assert staff_thread != old_thread
    assert not app.chat_message
    assert app.toggle[0].label == "Simulate booking timeout"
    app.chat_input[0].set_value("Staff question").run()
    ask.assert_called_with("Staff question", mode="staff", thread_id=staff_thread)

    button(app, "New conversation").click().run()
    assert app.session_state.thread_id != staff_thread
    assert not app.chat_message
    warm.assert_called_once_with()


@pytest.mark.parametrize(("clicked", "decision"), [("Approve", "approve"), ("Edit", "edit"), ("Cancel", "reject")])
def test_booking_review_actions(ui, monkeypatch, clicked, decision):
    app, _ = ui
    app.radio[0].set_value("staff").run()
    app.toggle[0].set_value(True).run()
    thread = app.session_state.thread_id
    summary = {
        "customer": "Test User", "device": "Dell Latitude", "service": "Laptop battery replacement",
        "price": 139, "starts_at": True, "source": "FAQ-10",
        "slot_id": "S-0002", "date": "2026-12-29", "time": "11:00",
    }
    monkeypatch.setattr(graph, "ask", lambda *args, **kwargs: answer(
        thread, "Review this booking.", status="needs_approval", summary=summary,
    ))

    def review(thread_id, decision, edits):
        assert store.data_dir() == app.session_state.demo.path
        assert store.simulate_booking_timeout()
        if decision == "reject":
            return answer(thread_id, "No booking was made.")
        return answer(thread_id, "Booked.", confirmed_bookings=[
            {"ok": True, "ref": "FX-1005", "recovered_after_timeout": True},
        ])

    resume = Mock(side_effect=review)
    monkeypatch.setattr(graph, "resume", resume)
    app.chat_input[0].set_value("Book a repair.").run()
    assert r"from \$139 AUD incl. GST [FAQ-10]" in [m.value.strip("*") for m in app.markdown]
    assert not app.chat_input
    button(app, clicked).click().run()

    if decision == "edit":
        app.text_input[0].set_value("ThinkPad")
        button(app, "Approve changes").click().run()
        resume.assert_called_once_with(thread, "edit", edits={"device": "ThinkPad"})
    else:
        resume.assert_called_once_with(thread, decision, edits=None)

    assert not app.exception
    assert app.session_state.pending is None
    assert not store.simulate_booking_timeout()
    if decision == "reject":
        assert not app.success
    else:
        assert "FX-1005" in app.success[0].value
        assert any("recovered its reference" in item.value for item in app.info)


def test_clarification_and_handoff(ui, monkeypatch):
    app, _ = ui
    thread = app.session_state.thread_id
    monkeypatch.setattr(graph, "ask", lambda *args, **kwargs: answer(
        thread, "Which laptop model?", status="needs_input", question="Which laptop model?",
    ))
    resume = Mock(return_value=answer(thread, "Please contact the front desk.", route="handoff"))
    monkeypatch.setattr(graph, "resume", resume)
    app.chat_input[0].set_value("Help with my laptop.").run()
    assert app.text_input[0].label == "Which laptop model?"
    app.text_input[0].set_value("Dell Latitude")
    button(app, "Send answer").click().run()
    resume.assert_called_once_with(thread, "input", edits="Dell Latitude")
    assert any("Staff will contact you" in item.value for item in app.warning)
    assert not app.exception


@pytest.mark.parametrize(("simulate", "drop_tool_context"), [(True, False), (True, True), (False, False)])
def test_staff_booking_timeout_through_real_approval(monkeypatch, simulate, drop_tool_context):
    original_limits = graph.TurnLimits

    class LimitsWithoutInheritedContext(original_limits):
        def wrap_tool_call(self, request, handler):
            token = store._demo_settings.set(None)
            try:
                return super().wrap_tool_call(request, handler)
            finally:
                store._demo_settings.reset(token)

    if drop_tool_context:
        monkeypatch.setattr(graph, "TurnLimits", LimitsWithoutInheritedContext)
    monkeypatch.setattr(tools, "warm_support_retrieval", lambda: None)
    app = AppTest.from_file(str(APP), default_timeout=10).run()
    try:
        check_staff_booking_timeout(app, monkeypatch, simulate)
    finally:
        app.session_state.demo.close()


def check_staff_booking_timeout(app, monkeypatch, simulate):
    demo = app.session_state.demo
    with demo.activate():
        before = store.load("bookings")
        slot = tools.find_free_slots(date_from="2026-12-29", limit=1)["slots"][0]

    class BookingModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    model = BookingModel(responses=[
        AIMessage(content="", tool_calls=[{
            "name": "create_booking",
            "id": "demo-booking-call",
            "args": {
                "customer_name": "Test User", "phone": "0400 999 000",
                "device": "Dell Latitude", "service": "laptop_battery", "slot_id": slot["slot_id"],
            },
        }]),
        AIMessage(content="The booking is confirmed."),
    ])
    monkeypatch.setattr(agents, "specialist_model", lambda: model)
    monkeypatch.setattr(graph, "router", lambda *args, **kwargs: {
        "route": graph.Route(route="booking", reason="Book a slot.", confidence=1),
        "router_model_used": "test",
    })
    observed_flags = []
    real_flag = store.simulate_booking_timeout

    def flag_read():
        enabled = real_flag()
        observed_flags.append(enabled)
        return enabled
    recovery_lookup = Mock(wraps=tools.find_booking_by_key)
    monkeypatch.setattr(store, "simulate_booking_timeout", flag_read)
    monkeypatch.setattr(tools, "find_booking_by_key", recovery_lookup)

    app.radio[0].set_value("staff").run()
    app.toggle(key="simulate_timeout").set_value(simulate).run()
    app.chat_input[0].set_value(f"Book {slot['slot_id']} for Test User.").run()
    with demo.activate():
        assert store.load("bookings") == before
    assert not observed_flags
    button(app, "Approve").click().run()

    assert not app.exception
    assert observed_flags == [simulate]
    with demo.activate():
        bookings = store.load("bookings")
    assert len(bookings) == len(before) + 1
    assert bookings[:-1] == before
    ref = bookings[-1]["ref"]
    booking = app.session_state.messages[-1][1]["confirmed_bookings"][0]
    assert booking["ref"] == ref
    assert booking.get("recovered_after_timeout", False) is simulate
    assert [item.value for item in app.success] == [f"Booking confirmed · {ref}"]
    has_note = any("recovered its reference" in item.value for item in app.info)
    assert has_note is simulate
    if simulate:
        recovery_lookup.assert_called_once_with(bookings[-1]["idempotency_key"])
        assert any(
            f"The booking system was slow to answer, but your booking was saved: {ref}" in item.value
            for item in app.markdown
        )
    else:
        recovery_lookup.assert_not_called()
