"""Persistent FixIt conversations, with approval before booking writes."""
from __future__ import annotations

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import lru_cache
from threading import Lock
from time import monotonic
from typing import NotRequired, TypedDict
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from fixit import store
from fixit.agents import create_booking, create_specialist_agents
from fixit.router import Route, RouterState, router
from fixit.tools import PRICE_LIST
from fixit.turn import Turn, TurnLimit

TURN_SECONDS = 30
RECURSION_LIMIT = 32
MIN_CONFIDENCE = 0.60
ESCALATION = re.compile(
    r"\b(?:refund\w*|complain\w*|legal|lawyers?|solicitors?|lawsuits?|sue|suing|"
    r"chargebacks?|ACCC|consumer\s+affairs)\b",
    re.IGNORECASE,
)
HANDOFF_REPLY = "A FixIt team member can help with this. Please contact the FixIt front desk."
FALLBACK_REPLY = "I can help with repair questions, quotes, appointment availability, and repair status. What do you need?"
REJECTED_REPLY = "The booking request was declined. No booking was made for that request."


class FixItState(RouterState):
    mode: str
    selected_route: str
    reply: str
    confirmed_bookings: list[dict]


class Answer(TypedDict):
    status: str
    thread_id: str
    reply: str
    route: str
    confidence: float | None
    router_model_used: str | None
    tools_called: list[str]
    latency_ms: int
    summary: NotRequired[dict]
    summaries: NotRequired[list[dict]]
    question: NotRequired[str]
    confirmed_bookings: NotRequired[list[dict]]


class TurnLimits(AgentMiddleware):
    def after_model(self, state, runtime):
        message = state["messages"][-1]
        if isinstance(message, AIMessage) and len(message.tool_calls) > 1:
            question = next((call for call in message.tool_calls if call["name"] == "ask_human"), None)
            if question is not None:
                # Get the missing information before running the other proposed tools.
                return {"messages": [message.model_copy(update={"tool_calls": [question]})]}

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        runtime.context.check_deadline()
        if runtime.context.rejected:
            return {"messages": [AIMessage(content=REJECTED_REPLY)], "jump_to": "end"}

    def wrap_tool_call(self, request, handler):
        turn: Turn = request.runtime.context
        turn.count_tool(request.tool_call["name"])
        if turn.demo_settings is not None:
            path, simulate_timeout = turn.demo_settings
            with store.demo_data(path, simulate_timeout=simulate_timeout):
                return handler(request)
        return handler(request)


def _escalation_check(state: FixItState) -> dict:
    message = state["messages"][-1].text
    return {"selected_route": "handoff" if ESCALATION.search(message) else "router"}


def _classify(state: FixItState, runtime: Runtime[Turn]) -> dict:
    turn = runtime.context
    turn.check_deadline()
    decision = router(state, deadline=turn.deadline)
    route = decision["route"]
    turn.classification = (route, decision["router_model_used"])
    turn.check_deadline()
    selected = route.route if route.confidence >= MIN_CONFIDENCE else "fallback"
    return {**decision, "selected_route": selected}


def _next_node(state: FixItState) -> str:
    return state["selected_route"]


def _reply(text: str) -> dict:
    return {"reply": text, "messages": [AIMessage(content=text)]}


def build_graph(model=None, *, checkpoint_path=None):
    """Compile the dispatcher with a lazily built specialist set for each mode."""
    specialists = {}
    build_lock = Lock()
    middleware = (TurnLimits(),)

    def specialist_node(name: str):
        def run(state: FixItState, runtime: Runtime[Turn]) -> dict:
            turn = runtime.context
            mode = state["mode"]
            try:
                with build_lock:
                    turn.check_deadline()
                    if mode not in specialists:
                        specialists[mode] = create_specialist_agents(
                            model=model, mode=mode, middleware=middleware,
                        )
                    agent = specialists[mode][name]
                turn.check_deadline()
                result = agent.invoke(
                    {"messages": state["messages"]},
                    config={"recursion_limit": RECURSION_LIMIT, "max_concurrency": 1},
                    context=turn,
                )
            except (TurnLimit, TimeoutError, GraphRecursionError):
                # Finish the parent node so a spent turn cannot retain an old interrupt.
                return {**_reply(HANDOFF_REPLY), "selected_route": "handoff"}
            messages = result["messages"][len(state["messages"]):]
            confirmed = [
                msg.artifact for msg in messages
                if isinstance(msg, ToolMessage) and msg.name == "create_booking"
                and isinstance(msg.artifact, dict) and msg.artifact.get("ok")
            ]
            recovered = list(dict.fromkeys(
                booking["ref"] for booking in confirmed if booking.get("recovered_after_timeout")
            ))
            if recovered:
                notice = f"The booking system was slow to answer, but your booking was saved: {', '.join(recovered)}."
                reply = "\n\n".join(filter(None, (messages[-1].text, notice)))
                messages[-1] = messages[-1].model_copy(update={"content": reply})
            return {"messages": messages, "reply": messages[-1].text, "confirmed_bookings": confirmed}

        return run

    graph = StateGraph(FixItState, context_schema=Turn)
    graph.add_node("escalation_check", _escalation_check)
    graph.add_node("handoff", lambda state: _reply(HANDOFF_REPLY))
    graph.add_node("router", _classify)
    graph.add_node("fallback", lambda state: _reply(FALLBACK_REPLY))
    graph.add_edge(START, "escalation_check")
    graph.add_conditional_edges("escalation_check", _next_node, ["handoff", "router"])
    graph.add_conditional_edges("router", _next_node, ["support", "quote", "booking", "fallback"])
    for name in ("support", "quote", "booking"):
        graph.add_node(name, specialist_node(name))
        graph.add_edge(name, END)
    graph.add_edge("handoff", END)
    graph.add_edge("fallback", END)
    path = checkpoint_path if checkpoint_path is not None else store.data_dir() / "checkpoints.sqlite"
    serde = JsonPlusSerializer(allowed_msgpack_modules=[(Route.__module__, Route.__name__)])
    return graph.compile(checkpointer=SqliteSaver(
        sqlite3.connect(path, check_same_thread=False), serde=serde,
    ))


_GRAPH = None
_session_graph = ContextVar("fixit_session_graph", default=None)
_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fixit-turn")
_THREAD_LOCKS = tuple(Lock() for _ in range(32))


@lru_cache
def _persistent_graph(path):
    return build_graph(checkpoint_path=path)


def _config(thread_id: str) -> dict:
    return {"recursion_limit": RECURSION_LIMIT, "configurable": {"thread_id": thread_id}}


@contextmanager
def use_graph(graph):
    """Select a session-owned graph for ask() and resume()."""
    token = _session_graph.set(graph)
    try:
        yield
    finally:
        _session_graph.reset(token)


def _answer(start, thread_id, state, turn) -> Answer:
    decision, model_used = turn.classification
    decision = decision or state.get("route")
    model_used = model_used or state.get("router_model_used")
    with turn.lock:
        tools_called = list(turn.calls)
    answer: Answer = {
        "status": "done",
        "thread_id": thread_id,
        "reply": state["reply"],
        "route": state["selected_route"],
        "confidence": decision.confidence if decision else None,
        "router_model_used": model_used,
        "tools_called": tools_called,
        "latency_ms": round((monotonic() - start) * 1000),
    }
    if confirmed := state.get("confirmed_bookings"):
        answer["confirmed_bookings"] = confirmed
    return answer


def _summary(args: dict) -> dict:
    price = PRICE_LIST.get(str(args.get("service")))
    slot = next((s for s in store.load("slots") if s["slot_id"] == args.get("slot_id")), {})
    return {
        "customer": args.get("customer_name"),
        "device": args.get("device"),
        "service": price[3] if price else args.get("service"),
        "service_key": args.get("service"),
        "price": price[0] if price else None,
        "starts_at": price[1] if price else None,
        "source": price[2] if price else None,
        "currency": "AUD incl. GST",
        "slot_id": args.get("slot_id"),
        "date": slot.get("date"),
        "time": slot.get("time"),
    }


def _pause_result(answer: Answer, pending) -> Answer:
    value = pending.value
    if value.get("type") == "input":
        answer.update(status="needs_input", reply=value["question"], question=value["question"])
    else:
        summaries = [_summary(action["args"]) for action in value["action_requests"]]
        answer.update(status="needs_approval", reply="Please review the proposed booking.")
        if len(summaries) == 1:
            answer["summary"] = summaries[0]
        else:
            answer["summaries"] = summaries
    return answer


def _pause_snapshot(pending) -> dict:
    value = pending.value
    if value.get("type") == "input":
        return value["turn"]
    return json.loads(value["action_requests"][0]["description"])


def _resume_command(pending, decision, edits) -> Command:
    value = pending.value
    if value.get("type") == "input":
        if decision != "input" or not isinstance(edits, str) or not edits.strip():
            raise ValueError('Use resume(thread_id, "input", edits="your answer").')
        response = edits.strip()
    else:
        actions = value["action_requests"]
        if decision not in ("approve", "edit", "reject"):
            raise ValueError("Booking decision must be approve, edit or reject.")
        if decision == "edit" and (
            len(actions) != 1 or not isinstance(edits, dict) or not edits
            or not edits.keys() <= create_booking.args.keys()
        ):
            raise ValueError("Edits must specify booking arguments for a single proposal.")
        decisions = []
        for action in actions:
            review = {"type": decision}
            if decision in ("approve", "edit"):
                args = {**action["args"], **edits} if decision == "edit" else action["args"]
                summary = _summary(args)
                if summary["price"] is None or summary["date"] is None:
                    raise ValueError("The proposal needs a priced service and a valid slot.")
                args = create_booking.args_schema.model_validate(args).model_dump()
                if decision == "edit":
                    review["edited_action"] = {"name": "create_booking", "args": args}
            decisions.append(review)
        response = {"decisions": decisions}
    return Command(resume={pending.id: response})


def _run(thread_id, *, message=None, mode=None, decision=None, edits=None) -> Answer:
    start = monotonic()
    turn = Turn(deadline=start + TURN_SECONDS, demo_settings=store.demo_settings())
    handoff = {"reply": HANDOFF_REPLY, "selected_route": "handoff"}
    lock = _THREAD_LOCKS[hash(thread_id) % len(_THREAD_LOCKS)]
    if not lock.acquire(timeout=TURN_SECONDS):
        return _answer(start, thread_id, handoff, turn)
    future = None
    try:
        graph = _session_graph.get() or _GRAPH
        if graph is None:
            graph = _persistent_graph(store.data_dir() / "checkpoints.sqlite")
        config = _config(thread_id)
        snapshot = graph.get_state(config)
        pending = snapshot.interrupts
        if message is not None:
            if snapshot.values.get("mode", mode) != mode:
                raise ValueError("Use a new thread_id to change mode.")
            if pending:
                saved = _pause_snapshot(pending[0])
                turn.calls.extend(saved["calls"])
                return _pause_result(_answer(start, thread_id, snapshot.values, turn), pending[0])
            inputs = {
                "messages": [HumanMessage(content=message)],
                "mode": mode, "route": None, "router_model_used": None, "reply": "",
                "confirmed_bookings": [],
            }
        else:
            if not pending:
                raise ValueError("This thread has no pending approval or question.")
            saved = _pause_snapshot(pending[0])
            turn.deadline = start + saved["remaining"]
            turn.calls.extend(saved["calls"])
            turn.resumed_question = pending[0].value.get("type") == "input"
            turn.rejected = decision == "reject"
            turn.classification = (snapshot.values.get("route"), snapshot.values.get("router_model_used"))
            inputs = _resume_command(pending[0], decision, edits)

        turn.check_deadline()
        future = _WORKERS.submit(copy_context().run, graph.invoke, inputs, config=config, context=turn)
        result = future.result(timeout=max(0, turn.deadline - monotonic()))
        if interrupts := result.get("__interrupt__"):
            return _pause_result(_answer(start, thread_id, result, turn), interrupts[0])
        turn.check_deadline()
        return _answer(start, thread_id, result, turn)
    except (TimeoutError, TurnLimit, GraphRecursionError):
        if future is not None:
            future.cancel()
        return _answer(start, thread_id, handoff, turn)
    finally:
        if future is None:
            lock.release()
        else:
            future.add_done_callback(lambda _: lock.release())


def ask(message: str, mode: str = "customer", thread_id: str | None = None) -> Answer:
    """Add a message to a conversation and run until a reply or interrupt."""
    if mode not in ("customer", "staff"):
        raise ValueError("mode must be 'customer' or 'staff'")
    return _run(thread_id or uuid4().hex, message=message, mode=mode)


def resume(thread_id: str, decision: str, edits: dict | str | None = None) -> Answer:
    """Resolve the next pending approval or supply an answer to a question."""
    if not thread_id:
        raise ValueError("A thread_id is required to resume.")
    return _run(thread_id, decision=decision, edits=edits)
