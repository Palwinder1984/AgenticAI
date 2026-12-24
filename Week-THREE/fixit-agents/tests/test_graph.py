import json
from threading import Event
from unittest.mock import Mock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from fixit import agents, graph, store, tools, turn
from fixit.demo import DemoSession
from fixit.router import Route


class ToolCallingFake(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def use_fake_models(monkeypatch, route, responses, confidence=.95, model_class=ToolCallingFake):
    classify = Mock(return_value={
        "route": Route(route=route, reason="Test classification", confidence=confidence),
        "router_model_used": "nebius:test-model",
    })
    monkeypatch.setattr(graph, "router", classify)
    monkeypatch.setattr(graph, "_GRAPH", graph.build_graph(model_class(responses=responses)))
    return classify


def call(name, args, number):
    return {"name": name, "args": args, "id": f"call-{number}"}


@pytest.mark.parametrize(("route", "tool", "args"), [
    ("support", "search_support_docs", {"question": "When are you open?"}),
    ("quote", "get_price", {"service": "laptop_battery"}),
    ("booking", "find_free_slots", {"date_from": "2026-12-29"}),
])
def test_ask_dispatches_to_specialist(monkeypatch, route, tool, args):
    monkeypatch.setattr(agents.fixit_tools, "search_support_docs", Mock(return_value={"ok": True}))
    use_fake_models(monkeypatch, route, [
        AIMessage(content="", tool_calls=[call(tool, args, 0)]),
        AIMessage(content=f"{route} reply"),
    ])

    result = graph.ask("Question", thread_id="test-thread")

    assert result == {
        "status": "done", "thread_id": "test-thread",
        "reply": f"{route} reply", "route": route, "confidence": .95,
        "router_model_used": "nebius:test-model", "tools_called": [tool],
        "latency_ms": result["latency_ms"],
    }
    assert result["latency_ms"] >= 0


@pytest.mark.parametrize(("service", "expected"), [
    ("laptop_battery", "from $139 AUD incl. GST [FAQ-10]"),
    ("diagnosis", "$49 AUD incl. GST [FAQ-07]"),
])
def test_quote_reply_uses_minimum_flag_currency_and_source(monkeypatch, service, expected):
    class QuoteFake(ToolCallingFake):
        def _generate(self, messages, *args, **kwargs):
            prompt = next(message.text for message in messages if isinstance(message, SystemMessage))
            assert '"from $X" when starts_at is true' in prompt
            assert '"$X" when starts_at is false' in prompt
            assert '"AUD incl. GST"' in prompt and "square brackets" in prompt
            if not isinstance(messages[-1], ToolMessage):
                return super()._generate(messages, *args, **kwargs)

            price = json.loads(messages[-1].text)["matches"][0]
            prefix = "from " if price["starts_at"] else ""
            reply = f"{prefix}${price['price']} AUD incl. GST [{price['source']}]"
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=reply))])

    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="", tool_calls=[call("get_price", {"service": service}, 0)]),
    ], model_class=QuoteFake)

    result = graph.ask(f"How much is {service}?")

    assert result["tools_called"] == ["get_price"]
    assert result["reply"] == expected


def test_multi_service_quote_uses_one_variant_per_service(monkeypatch):
    calculate = Mock(wraps=tools.quote_calculator)
    monkeypatch.setattr(agents.fixit_tools, "quote_calculator", calculate)

    class MultiQuoteFake(ToolCallingFake):
        def _generate(self, messages, *args, **kwargs):
            prompt = next(message.text for message in messages if isinstance(message, SystemMessage))
            assert "one price and one service key per requested service" in prompt
            assert "always call quote_calculator" in prompt
            assert "default to the standard laptop screen" in prompt
            assert '"Assuming a standard laptop screen (non-touchscreen)."' in prompt
            last = messages[-1]
            if not isinstance(last, ToolMessage) or last.name != "quote_calculator":
                return super()._generate(messages, *args, **kwargs)

            assert json.loads(last.text)["total"] == 328
            return ChatResult(generations=[ChatGeneration(message=AIMessage(
                content="The total is $328.",
            ))])

    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="", tool_calls=[
            call("get_price", {"service": "laptop screen"}, 1),
            call("get_price", {"service": "laptop battery"}, 2),
        ]),
        AIMessage(content="", tool_calls=[
            call("quote_calculator", {"items": ["laptop_screen", "laptop_battery"]}, 3),
        ]),
    ], model_class=MultiQuoteFake)

    result = graph.ask("laptop screen and battery")

    calculate.assert_called_once_with(["laptop_screen", "laptop_battery"])
    assert result["tools_called"] == ["get_price", "get_price", "quote_calculator"]
    assert "standard laptop screen (non-touchscreen)" in result["reply"]
    assert result["reply"].splitlines()[2:] == [
        "- laptop screen replacement: from $189 AUD incl. GST [FAQ-08]",
        "- laptop battery replacement: from $139 AUD incl. GST [FAQ-10]",
        "",
        "**Total: from $328 AUD incl. GST** [FAQ-08] [FAQ-10]",
    ]


def test_quote_asks_about_ambiguous_phone_screen_before_total(monkeypatch):
    calculate = Mock(wraps=tools.quote_calculator)
    monkeypatch.setattr(agents.fixit_tools, "quote_calculator", calculate)
    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="", tool_calls=[
            call("get_price", {"service": "phone screen"}, 1),
            call("get_price", {"service": "phone battery"}, 2),
        ]),
        AIMessage(content="Which phone screen do you need: Android, iPhone, or OLED?"),
    ])

    result = graph.ask("Quote a phone screen and battery.")

    calculate.assert_not_called()
    assert "Which phone screen" in result["reply"]
    assert "Total:" not in result["reply"]


def test_phone_variant_lookup_precedes_clarification_and_single_price(monkeypatch):
    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="Which phone screen, iPhone or Android?"),
        AIMessage(content="From $129 for Android or $169 for iPhone. Which one?"),
        AIMessage(content="", tool_calls=[
            call("quote_calculator", {"items": ["phone_screen_iphone"]}, 3),
        ]),
        AIMessage(content="From $169 AUD incl. GST [FAQ-09]."),
    ])

    first = graph.ask("How much for a phone screen replacement, iPhone or Android?")
    assert first["tools_called"] == ["get_price"]
    assert first["reply"] == "Which phone screen do you need: Android, iPhone, or OLED?"

    final = graph.ask("An iPhone 11 with standard LCD.", thread_id=first["thread_id"])
    assert final["tools_called"] == ["get_price"]
    assert "$169 AUD incl. GST [FAQ-09]" in final["reply"]


def test_plain_booking_phone_question_uses_input_interrupt(monkeypatch):
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="What phone number should I use for the booking?"),
        AIMessage(content="Thanks for the phone number."),
    ])

    pending = graph.ask("Book slot S-0002 for Eval Tester, Dell Latitude battery replacement.")
    assert pending["status"] == "needs_input"
    assert pending["tools_called"] == ["ask_human"]
    answer = graph.resume(pending["thread_id"], "input", edits="0400 999 000")
    assert answer["status"] == "done"


@pytest.mark.parametrize("message", [
    "I want a REFUND.", "I have a complaint.", "This is a legal matter.",
    "I'm filing a chargeback.", "I'll contact the ACCC.", "I'm calling consumer affairs.",
])
def test_escalation_skips_router(monkeypatch, message):
    classify = use_fake_models(monkeypatch, "quote", [])
    result = graph.ask(message)
    assert result["route"] == "handoff"
    assert result["router_model_used"] is result["confidence"] is None
    assert result["tools_called"] == []
    classify.assert_not_called()


@pytest.mark.parametrize(("route", "confidence"), [("fallback", .95), ("quote", .59)])
def test_ask_falls_back_without_building_specialists(monkeypatch, route, confidence):
    use_fake_models(monkeypatch, route, [], confidence=confidence)
    factory = Mock(side_effect=AssertionError("Specialists should not be built"))
    monkeypatch.setattr(graph, "create_specialist_agents", factory)

    result = graph.ask("Question")

    assert result["route"] == "fallback"
    assert result["confidence"] == confidence
    assert result["tools_called"] == []
    factory.assert_not_called()


def test_specialists_built_once_per_mode(monkeypatch):
    factory = Mock(wraps=agents.create_specialist_agents)
    monkeypatch.setattr(graph, "create_specialist_agents", factory)
    original_create = agents.create_agent
    capture = Mock(wraps=original_create)
    monkeypatch.setattr(agents, "create_agent", capture)
    use_fake_models(monkeypatch, "booking", [AIMessage(content="Availability reply")])

    for mode in ("customer", "staff", "customer", "staff"):
        assert graph.ask("Question", mode=mode)["reply"] == "Availability reply"

    assert [entry.kwargs["mode"] for entry in factory.call_args_list] == ["customer", "staff"]
    booking_sets = [entry for entry in capture.call_args_list if entry.kwargs["name"] == "booking_agent"]
    assert len(booking_sets) == 2
    assert all("create_booking" in {tool.name for tool in entry.args[1]} for entry in booking_sets)


@pytest.mark.parametrize("batch", [False, True])
def test_tool_budget_hands_off_before_seventh_call(monkeypatch, batch):
    price = Mock(wraps=agents.fixit_tools.get_price)
    monkeypatch.setattr(agents.fixit_tools, "get_price", price)
    calls = [call("get_price", {"service": "laptop_battery"}, n) for n in range(7)]
    groups = [calls] if batch else [[item] for item in calls]
    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="", tool_calls=group) for group in groups
    ])

    result = graph.ask("Question")

    assert result["route"] == "handoff"
    assert result["tools_called"] == ["get_price"] * 6
    assert price.call_count == 6


def test_exactly_six_tools_can_complete_a_turn(monkeypatch):
    use_fake_models(monkeypatch, "quote", [
        AIMessage(content="", tool_calls=[
            call("get_price", {"service": "laptop_battery"}, n) for n in range(6)
        ]),
        AIMessage(content="Done"),
    ])
    result = graph.ask("Question")
    assert result["reply"] == "Done"
    assert len(result["tools_called"]) == 6


def test_deadline_returns_handoff_while_blocking_call_is_in_flight(monkeypatch):
    release = Event()
    returned = Event()
    classify = use_fake_models(monkeypatch, "quote", [])
    route_result = classify.return_value

    def slow_router(*args, **kwargs):
        release.wait(5)
        returned.set()
        return route_result

    classify.side_effect = slow_router
    monkeypatch.setattr(graph, "TURN_SECONDS", .1)
    try:
        result = graph.ask("Question")
        assert result["route"] == "handoff"
        assert not returned.is_set()
        assert result["latency_ms"] < 1000
    finally:
        release.set()


def test_recursion_limit_returns_handoff(monkeypatch):
    use_fake_models(monkeypatch, "quote", [])
    monkeypatch.setattr(graph, "RECURSION_LIMIT", 1)
    assert graph.ask("Question")["route"] == "handoff"


@pytest.fixture
def booking_request():
    slots = tools.find_free_slots(date_from="2026-12-29", limit=2)["slots"]
    args = {
        "customer_name": "Test User", "phone": "0400 999 000", "device": "Dell Latitude",
        "service": "laptop_battery", "slot_id": slots[0]["slot_id"],
    }
    return args, slots


@pytest.mark.parametrize("decision", ["approve", "reject", "edit"])
def test_booking_requires_approval(monkeypatch, booking_request, decision):
    args, slots = booking_request
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
        AIMessage(content="Booking reviewed."),
    ])
    initial_bookings = store.load("bookings")
    initial_slots = store.load("slots")

    pending = graph.ask("Book that battery replacement.")

    assert pending["status"] == "needs_approval"
    assert pending["summary"] == {
        "customer": "Test User", "device": "Dell Latitude",
        "service": tools.PRICE_LIST["laptop_battery"][3], "service_key": "laptop_battery",
        "price": 139, "starts_at": tools.PRICE_LIST["laptop_battery"][1], "currency": "AUD incl. GST",
        "source": "FAQ-10",
        "slot_id": slots[0]["slot_id"], "date": slots[0]["date"], "time": slots[0]["time"],
    }
    assert store.load("bookings") == initial_bookings
    assert store.load("slots") == initial_slots
    assert graph.ask("I approve", thread_id=pending["thread_id"])["status"] == "needs_approval"
    assert store.load("bookings") == initial_bookings

    edits = {"slot_id": slots[1]["slot_id"]} if decision == "edit" else None
    result = graph.resume(pending["thread_id"], decision, edits)

    assert result["status"] == "done"
    if decision == "reject":
        assert result["reply"] == graph.REJECTED_REPLY
        assert store.load("bookings") == initial_bookings
        assert store.load("slots") == initial_slots
    else:
        assert result["tools_called"] == ["create_booking"]
        bookings = store.load("bookings")
        assert len(bookings) == len(initial_bookings) + 1
        assert bookings[-1]["slot_id"] == (edits or args)["slot_id"]
    with pytest.raises(ValueError, match="no pending"):
        graph.resume(pending["thread_id"], decision, edits)


def test_booking_recovers_timeout_after_approval(monkeypatch, booking_request):
    args, _ = booking_request
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
        AIMessage(content="Your booking is confirmed."),
    ])
    monkeypatch.setenv("FIXIT_SIMULATE_TIMEOUT", "1")
    initial_count = len(store.load("bookings"))
    pending = graph.ask("Book a battery replacement.")
    assert pending["status"] == "needs_approval"

    result = graph.resume(pending["thread_id"], "approve")

    assert len(store.load("bookings")) == initial_count + 1
    ref = store.load("bookings")[-1]["ref"]
    assert f"The booking system was slow to answer, but your booking was saved: {ref}." in result["reply"]
    assert result["confirmed_bookings"] == [
        {"ok": True, "ref": ref, "recovered_after_timeout": True},
    ]
    state = graph._GRAPH.get_state(graph._config(pending["thread_id"]))
    assert any("recovered_after_timeout" in message.text for message in state.values["messages"])


def test_demo_sessions_isolate_data_and_timeout_in_graph_workers(monkeypatch, booking_request):
    args, _ = booking_request
    use_fake_models(monkeypatch, "booking", [])
    build = graph.build_graph

    def build_demo(**kwargs):
        return build(ToolCallingFake(responses=[
            AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
            AIMessage(content="Booked."),
        ]), **kwargs)

    monkeypatch.setattr(graph, "build_graph", build_demo)
    before = store.load("bookings")
    first, second = DemoSession(), DemoSession()
    try:
        for session, simulate in ((first, True), (second, False)):
            with session.activate(simulate_timeout=simulate):
                assert store.load("bookings") == before
                pending = graph.ask("Book the repair.", mode="staff")
                result = graph.resume(pending["thread_id"], "approve")
                assert result["confirmed_bookings"][0].get("recovered_after_timeout", False) is simulate
                assert len(store.load("bookings")) == len(before) + 1
        assert store.load("bookings") == before
        assert first.path != second.path
    finally:
        first.close()
        second.close()


def test_unpriced_booking_proposal_cannot_be_approved(monkeypatch, booking_request):
    args, _ = booking_request
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[call("create_booking", {**args, "service": "battery"}, 0)]),
        AIMessage(content="Your booking is FX-1005."),
    ])
    before = store.load("bookings")
    pending = graph.ask("Book a battery replacement.")
    assert pending["summary"]["price"] is None
    with pytest.raises(ValueError, match="priced service"):
        graph.resume(pending["thread_id"], "approve")
    assert store.load("bookings") == before

    graph.resume(pending["thread_id"], "edit", {"service": args["service"]})
    assert store.load("bookings")[-1]["service"] == args["service"]
    assert len(store.load("bookings")) == len(before) + 1


def test_each_booking_tool_call_is_gated(monkeypatch, booking_request):
    args, slots = booking_request
    other = {**args, "slot_id": slots[1]["slot_id"]}
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
        AIMessage(content="", tool_calls=[call("create_booking", other, 1)]),
        AIMessage(content="Done."),
    ])
    initial_count = len(store.load("bookings"))
    first = graph.ask("Book those slots.")
    assert first["status"] == "needs_approval"
    assert len(store.load("bookings")) == initial_count

    second = graph.resume(first["thread_id"], "approve")
    assert second["status"] == "needs_approval"
    assert second["summary"]["slot_id"] == other["slot_id"]
    assert len(store.load("bookings")) == initial_count + 1

    done = graph.resume(second["thread_id"], "approve")
    assert done["status"] == "done"
    assert len(store.load("bookings")) == initial_count + 2


def test_batched_writes_are_all_presented_before_approval(monkeypatch, booking_request):
    args, slots = booking_request
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[
            call("create_booking", args, 0),
            call("create_booking", {**args, "slot_id": slots[1]["slot_id"]}, 1),
        ]),
        AIMessage(content="Both bookings were made."),
    ])
    before = len(store.load("bookings"))
    pending = graph.ask("Book both slots.")
    assert pending["status"] == "needs_approval"
    assert [summary["slot_id"] for summary in pending["summaries"]] == [s["slot_id"] for s in slots]
    assert len(store.load("bookings")) == before
    assert graph.resume(pending["thread_id"], "approve")["tools_called"] == [
        "create_booking", "create_booking",
    ]
    assert len(store.load("bookings")) == before + 2


def test_ask_human_interrupt_and_answer(monkeypatch):
    use_fake_models(monkeypatch, "support", [
        AIMessage(content="", tool_calls=[call("ask_human", {"question": "Which device?"}, 0)]),
        AIMessage(content="Thanks for clarifying."),
    ])

    pending = graph.ask("I need repair advice.")
    assert pending["status"] == "needs_input"
    assert pending["question"] == "Which device?"
    result = graph.resume(pending["thread_id"], "input", edits="Dell Latitude")

    assert result["status"] == "done"
    assert result["tools_called"] == ["ask_human"]
    state = graph._GRAPH.get_state(graph._config(pending["thread_id"]))
    assert any("Dell Latitude" in message.text for message in state.values["messages"])


def test_waiting_for_human_does_not_spend_deadline(monkeypatch, booking_request):
    args, _ = booking_request
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
        AIMessage(content="Booked."),
    ])
    pending = graph.ask("Book a battery replacement.")
    clock = graph.monotonic
    monkeypatch.setattr(graph, "monotonic", lambda: clock() + 7200)
    monkeypatch.setattr(turn, "monotonic", lambda: clock() + 7200)
    assert graph.resume(pending["thread_id"], "approve")["reply"] == "Booked."


def test_tool_budget_carries_across_pause_and_resets_on_new_turn(monkeypatch):
    read = call("get_repair_status", {"booking_ref": "FX-1001", "phone": "0400 999 000"}, 0)
    before = [{**read, "id": f"read-{i}"} for i in range(5)]
    use_fake_models(monkeypatch, "booking", [
        AIMessage(content="", tool_calls=before),
        AIMessage(content="", tool_calls=[call("ask_human", {"question": "Which device?"}, 10)]),
        AIMessage(content="", tool_calls=[read]),
        AIMessage(content="", tool_calls=[read]),
        AIMessage(content="New turn complete."),
    ])
    pending = graph.ask("Help with my repair.")
    assert pending["status"] == "needs_input"
    interrupted = graph.resume(pending["thread_id"], "input", edits="Dell Latitude")
    assert interrupted["route"] == "handoff"
    assert interrupted["tools_called"] == ["get_repair_status"] * 5 + ["ask_human"]

    followup = graph.ask("Check the status again.", thread_id=pending["thread_id"])
    assert followup["reply"] == "New turn complete."
    assert followup["tools_called"] == ["get_repair_status"]


def test_restart_preserves_conversation_and_pending_approval(monkeypatch, booking_request):
    args, slots = booking_request
    classify = use_fake_models(monkeypatch, "booking", [
        AIMessage(content=f"The first slot is {slots[0]['slot_id']}."),
    ])
    first = graph.ask("What times are free?")
    thread = first["thread_id"]
    graph._GRAPH.checkpointer.conn.close()

    model = ToolCallingFake(responses=[
        AIMessage(content="", tool_calls=[call("create_booking", args, 0)]),
    ])
    monkeypatch.setattr(graph, "_GRAPH", graph.build_graph(model))
    pending = graph.ask("Book the first one.", thread_id=thread)
    assert pending["status"] == "needs_approval"
    assert first["reply"] in [msg.text for msg in classify.call_args.args[0]["messages"]]
    assert pending["summary"]["slot_id"] == slots[0]["slot_id"]
    graph._GRAPH.checkpointer.conn.close()

    model = ToolCallingFake(responses=[AIMessage(content="Your booking is FX-1005.")])
    monkeypatch.setattr(graph, "_GRAPH", graph.build_graph(model))
    assert graph.resume(thread, "approve")["reply"] == "Your booking is FX-1005."
    assert store.load("bookings")[-1]["slot_id"] == slots[0]["slot_id"]
