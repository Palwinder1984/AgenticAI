"""Streamlit chat and human review for the fictional FixIt repair shop."""
from __future__ import annotations

import re
from html import escape
from uuid import uuid4

import streamlit as st

from fixit import graph, store
from fixit.demo import DemoSession
from fixit.tools import warm_support_retrieval

EXAMPLES = {
    "customer": (
        "What are FixIt's opening hours?",
        "How much is a laptop battery replacement?",
        "Which drop-off slots are available from 2026-12-29?",
        "I'd like a refund for my repair.",
    ),
    "staff": (
        "What do past tickets say about overheating laptops?",
        "Quote a laptop battery and a diagnosis.",
        "Which drop-off slots are available from 2026-12-29?",
        "Check repair FX-1001 for 0400 111 201.",
    ),
}
FAQ_ID = re.compile(r"\bFAQ-\d+\b", re.IGNORECASE)
STYLE = """
<style>
  .stApp { background: #f4f8f8; color: #183333; }
  [data-testid="stHeader"] { background: transparent; }
  [data-testid="stSidebar"] { background: #e9f3f1; border-right: 1px solid #d1e4df; }
  .block-container { max-width: 52rem; padding-top: 3.2rem; }
  .fixit-header { background: linear-gradient(122deg,#0e655d,#104841);
    border-radius: 18px; color: #f4fffb; padding: 1.5rem 1.75rem; }
  .fixit-header h1 { color: inherit; font-size: clamp(1.65rem, 4.2vw, 2.5rem);
    letter-spacing: -.04em; margin: 0; padding: 0; }
  .fixit-header p { margin: .35rem 0 0; color: #d5f3e9; }
  [data-testid="stChatMessage"] { border: 1px solid #d7e7e3; border-radius: 16px;
    background: #fff; color: #183333; }
  [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    background: #eaf7f4; }
  .fixit-meta { display: flex; gap: .45rem .6rem; flex-wrap: wrap; align-items: center;
    color: #3d5c59; font-size: .8rem; }
  .fixit-route, .fixit-source { display: inline-block; border-radius: 999px;
    padding: .19rem .62rem; font-weight: 650; }
  .fixit-route { background: #d8f3eb; color: #07594b; }
  .fixit-source { background: #eef6f5; color: #15574f; border: 1px solid #bcded6;
    margin: .1rem .35rem .18rem 0; font-size: .78rem; }
  @media (max-width: 640px) {
    .block-container { padding-inline: .85rem; }
    .fixit-header { padding: 1.1rem 1.15rem; }
  }
</style>
"""


@st.cache_resource(show_spinner="Getting the repair knowledge base ready…")
def warm_retrieval() -> None:
    warm_support_retrieval()


def reset_chat() -> None:
    st.session_state.update(
        thread_id=uuid4().hex, messages=[], pending=None, editing=False, router_model=None,
    )


def reply_metadata(answer: graph.Answer) -> None:
    route = escape(answer["route"].capitalize())
    tools = escape(", ".join(answer["tools_called"]) or "None")
    st.html(
        f'<div class="fixit-meta"><span class="fixit-route">{route}</span>'
        f'<span>{answer["latency_ms"]:,} ms</span><span>Tools: {tools}</span></div>'
    )


def source_chips(text: str) -> None:
    ids = dict.fromkeys(match.upper() for match in FAQ_ID.findall(text))
    if ids:
        chips = "".join(f'<span class="fixit-source">{faq}</span>' for faq in ids)
        st.html(f'<div aria-label="FAQ sources">{chips}</div>')


def render_reply(answer: graph.Answer) -> None:
    reply_metadata(answer)
    if answer["route"] == "handoff":
        st.warning("Demo handoff · Staff will contact you in the shop workflow.")
        st.caption("This demo records the conversation and sends no notification.")
    if answer["reply"]:
        st.markdown(answer["reply"])
        source_chips(answer["reply"])
    for booking in answer.get("confirmed_bookings", []):
        st.success(f"Booking confirmed · {booking['ref']}")
        if booking.get("recovered_after_timeout"):
            st.info("The booking service timed out. FixIt found the saved booking and recovered its reference.")


def record_reply(answer: graph.Answer) -> None:
    state = st.session_state
    state.thread_id = answer["thread_id"]
    if answer["router_model_used"] is not None:
        state.router_model = answer["router_model_used"]
    if answer["status"] in ("needs_approval", "needs_input"):
        state.pending = answer
    else:
        state.pending = None
        state.messages.append(("assistant", answer))
    state.editing = False


def submit_review(decision: str, edits: dict | str | None = None) -> None:
    state = st.session_state
    simulate = state.active_mode == "staff" and state.get("simulate_timeout", False)
    try:
        with st.spinner("Updating the conversation…"), state.demo.activate(simulate_timeout=simulate):
            answer = graph.resume(state.thread_id, decision, edits=edits)
    except ValueError as error:
        st.error(str(error))
        return
    except Exception:
        st.error("FixIt could not finish this request. Please try again.")
        return
    if decision == "input":
        state.messages.append(("assistant", state.pending))
        state.messages.append(("user", edits))
    record_reply(answer)
    st.rerun()


def booking_summary(summary: dict) -> None:
    left, right = st.columns(2)
    with left:
        st.caption("Customer")
        st.write(summary["customer"])
        st.caption("Device")
        st.write(summary["device"])
    with right:
        st.caption("Service")
        st.write(summary["service"])
        st.caption("Slot")
        st.write(f"{summary['date']} · {summary['time']} · {summary['slot_id']}")
    if summary["price"] is None:
        st.warning("A price is unavailable for this proposal.")
    else:
        prefix = "from " if summary["starts_at"] else ""
        st.markdown(rf"**{prefix}\${summary['price']} AUD incl. GST [{summary['source']}]**")
        source_chips(summary["source"])


def edit_booking(summary: dict) -> None:
    with st.session_state.demo.activate():
        slots = store.load("slots")
    current = summary["slot_id"]
    by_id = {slot["slot_id"]: slot for slot in slots if slot["booked_by"] is None}
    choices = [current, *(key for key in by_id if key != current)]

    def slot_label(key):
        if key == current:
            return f"{summary['date']} · {summary['time']} · {key}"
        slot = by_id[key]
        return f"{slot['date']} · {slot['time']} · {slot['kind']} · {key}"

    with st.form("edit_booking"):
        slot_id = st.selectbox("Slot", choices, format_func=slot_label)
        device = st.text_input("Device", value=summary["device"] or "")
        if st.form_submit_button("Approve changes", type="primary"):
            edits = {field: value for field, value in {"slot_id": slot_id, "device": device.strip()}.items()
                     if summary[field] != value}
            if not edits or not device.strip():
                st.warning("Choose a different slot or enter an updated device.")
            else:
                submit_review("edit", edits)


def render_pending(answer: graph.Answer) -> None:
    with st.container(border=True):
        reply_metadata(answer)
        if answer["status"] == "needs_input":
            with st.form("clarification", clear_on_submit=True):
                text = st.text_input(answer["question"])
                if st.form_submit_button("Send answer", type="primary"):
                    if text.strip():
                        submit_review("input", text.strip())
                    else:
                        st.warning("Enter an answer to continue.")
            return

        st.subheader("Review booking")
        summaries = answer.get("summaries") or [answer["summary"]]
        for index, summary in enumerate(summaries):
            if index:
                st.divider()
            booking_summary(summary)
        valid = all(item["price"] is not None and item["date"] for item in summaries)
        approve, edit, cancel = st.columns(3)
        if approve.button("Approve", type="primary", disabled=not valid, width="stretch"):
            submit_review("approve")
        if edit.button("Edit", disabled=len(summaries) != 1, width="stretch"):
            st.session_state.editing = True
        if cancel.button("Cancel", width="stretch"):
            submit_review("reject")
        if st.session_state.editing:
            edit_booking(summaries[0])


def main() -> None:
    st.set_page_config(page_title="FixIt Repair Desk", page_icon="🔧", layout="centered")
    st.html(STYLE)
    state = st.session_state
    if "demo" not in state:
        state.demo = DemoSession()
        reset_chat()

    with st.sidebar:
        st.header("FixIt Repair Desk")
        mode = st.radio("Mode", ("customer", "staff"), format_func=str.capitalize, horizontal=True)
        if state.get("active_mode") != mode:
            reset_chat()
            state.active_mode = mode
        if st.button("New conversation", width="stretch"):
            reset_chat()
        if mode == "staff":
            st.toggle("Simulate booking timeout", key="simulate_timeout",
                      help="Save the booking, then simulate a lost reply to demonstrate recovery.")
        st.subheader("Example questions")
        example = None
        for index, question in enumerate(EXAMPLES[mode]):
            if st.button(question, key=f"example_{index}", disabled=state.pending is not None, width="stretch"):
                example = question
        st.caption(f"Router model: {state.router_model or 'Waiting for a routed question'}")

    st.html(
        '<div class="fixit-header"><h1>FixIt Repair Desk</h1>'
        '<p>Repair advice, quotes, drop-off bookings, and repair status.</p></div>'
    )
    try:
        warm_retrieval()
    except Exception:
        st.error("The repair knowledge base could not start. Reload the app to try again.")
        st.stop()
    if mode == "staff":
        st.info("Staff demo mode · Internal repair tickets may appear in answers.")
    if not state.messages:
        st.caption("Fictional demo · Try an example or ask about your device.")
    for role, entry in state.messages:
        with st.chat_message(role):
            if role == "assistant":
                render_reply(entry)
            else:
                st.markdown(entry)
    if state.pending:
        render_pending(state.pending)
        return

    typed = st.chat_input("Ask about a repair, quote, or booking")
    if message := (example or typed or "").strip():
        try:
            with st.spinner("Checking with FixIt…"), state.demo.activate():
                answer = graph.ask(message, mode=mode, thread_id=state.thread_id)
        except Exception:
            st.error("FixIt could not answer right now. Please try again.")
            return
        state.messages.append(("user", message))
        record_reply(answer)
        st.rerun()


if __name__ == "__main__":
    main()
