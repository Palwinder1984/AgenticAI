"""LangChain specialist agents for FixIt (build step 2)."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, HumanInTheLoopMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.runtime import get_runtime
from langgraph.types import interrupt

from fixit import tools as fixit_tools
from fixit.models import specialist_model

BookingService = Literal[tuple(fixit_tools.PRICE_LIST)]


# Keep the plain functions in fixit.tools independently testable. These thin adapters
# expose their existing docstrings verbatim as the model-facing tool descriptions.
def _make_support_tool(mode: str):
    if mode not in ("customer", "staff"):
        raise ValueError("mode must be 'customer' or 'staff'")

    @tool(description=fixit_tools.search_support_docs.__doc__)
    def search_support_docs(question: str) -> dict:
        return fixit_tools.search_support_docs(question, mode)

    return search_support_docs


@tool(description=fixit_tools.get_price.__doc__)
def get_price(service: str) -> dict:
    """Look up the price of ONE service by name or key, e.g. 'laptop screen' or 'laptop_screen'."""
    return fixit_tools.get_price(service)


@tool(description=fixit_tools.quote_calculator.__doc__, response_format="content_and_artifact")
def quote_calculator(items: list[str]) -> tuple[dict, dict]:
    quote = fixit_tools.quote_calculator(items)
    return quote, {"quote": quote, "items": items}


class QuoteOutput(AgentMiddleware):
    def after_model(self, state, runtime):
        final = state["messages"][-1]
        if not isinstance(final, AIMessage) or final.tool_calls:
            return None
        for message in reversed(state["messages"][:-1]):
            if isinstance(message, HumanMessage):
                break
            if isinstance(message, ToolMessage) and message.name == "quote_calculator":
                if not isinstance(message.artifact, dict):
                    return None
                quote = message.artifact["quote"]
                if quote["ok"] and len(quote["lines"]) >= 2 and not quote["unknown_items"]:
                    content = fixit_tools.format_multi_service_quote(quote, message.artifact["items"])
                    return {"messages": [final.model_copy(update={"content": content})]}
                return None
        return None


@tool(description=fixit_tools.find_free_slots.__doc__)
def find_free_slots(kind: str = "dropoff", date_from: str | None = None, limit: int = 5) -> dict:
    """Free appointment slots from date_from (YYYY-MM-DD, default today). kind: dropoff | onsite."""
    return fixit_tools.find_free_slots(kind, date_from, limit)


@tool(description=fixit_tools.get_repair_status.__doc__)
def get_repair_status(booking_ref: str, phone: str) -> dict:
    """Status of a booking. Needs the booking reference AND the phone number on the booking."""
    return fixit_tools.get_repair_status(booking_ref, phone)


@tool(description=fixit_tools.create_booking.__doc__, response_format="content_and_artifact")
def create_booking(
    customer_name: str,
    phone: str,
    device: str,
    service: BookingService,
    slot_id: str,
) -> tuple[dict, dict]:
    key_parts = json.dumps([fixit_tools._digits(phone), slot_id, service])
    key = hashlib.sha256(key_parts.encode("utf-8")).hexdigest()
    try:
        result = fixit_tools.create_booking(customer_name, phone, device, service, slot_id, key)
    except fixit_tools.BookingTimeout:
        booking = fixit_tools.find_booking_by_key(key)
        if booking is not None:
            result = {"ok": True, "ref": booking["ref"], "recovered_after_timeout": True}
        else:
            result = {
                "ok": False,
                "error": "booking service timed out",
                "hint": "Tell the customer to try again shortly; nothing was booked.",
            }
    return result, result


@tool(description=fixit_tools.ask_human.__doc__)
def ask_human(question: str, reason: str = "") -> dict:
    request = fixit_tools.ask_human(question, reason)
    runtime = get_runtime()
    if runtime.context is not None:
        request["turn"] = runtime.context.pause_snapshot()
    answer = interrupt({"type": "input", **request})
    return {"ok": True, "answer": answer}


def _approval_description(tool_call, state, runtime) -> str:
    """Save time and tool accounting along with the middleware's approval request."""
    if runtime.context is None:
        return "Please review this booking request."
    runtime.context.check_deadline()
    return json.dumps(runtime.context.pause_snapshot())


SUPPORT_PROMPT = """You are FixIt's support specialist. Search the support documents before answering and cite their IDs. Never invent an answer or a price, never show internal tickets in customer mode, and never take payment. Ask a human when evidence or required details are missing, or for refunds, complaints, or legal issues."""

QUOTE_PROMPT = """You are FixIt's quote specialist. Use get_price separately for each requested service.
Choose one price and one service key per requested service. Lookup matches for variants are alternatives, not additional repairs.
Use the variant the customer specified. If it is unspecified, ask which variant they need, or use a clear standard option and state that assumption in the quote.
For "laptop screen and battery", default to the standard laptop screen and select laptop_screen and laptop_battery. Whenever you default to that screen, begin the reply with "Assuming a standard laptop screen (non-touchscreen)." Do not include the touchscreen variant unless requested. For an unspecified phone screen, ask which variant (Android, iPhone, or OLED) if the device details do not resolve it.
For two or more services, always call quote_calculator with one selected key per service in request order before quoting a total. If a choice or price is missing, ask for it before giving a total.
Use the calculator's lines and total verbatim for amounts. Show one line per service, then a separate bold total line.
For each price, say "from $X" when starts_at is true and "$X" when starts_at is false.
Always include "AUD incl. GST" and cite the FAQ source from the tool in square brackets, for example: from $139 AUD incl. GST [FAQ-10].
Format the total as "**Total: from $X AUD incl. GST**" when total_is_minimum is true, or "**Total: $X AUD incl. GST**" otherwise. Put the calculator's bracketed FAQ sources after the bold total.
Never invent a price, do arithmetic yourself, create a booking, or take payment.
If the repair is unclear or unpriced, explain that and ask for the missing detail."""

BOOKING_PROMPT = """You are FixIt's booking specialist. Use tools for slots and status checks. Preserve the order and IDs of offered slots so you can resolve follow-ups like 'book the first one'. When the customer requests a booking and you have the required details, call create_booking to request human approval. Use the exact service key from the tool schema, such as laptop_battery for a laptop battery replacement. The tool pauses automatically for approval. Ask a human for missing details. Only confirm a booking using the reference returned by the tool. If it was rejected, acknowledge the cancellation and do not retry. Never reveal status without both the booking reference and phone, change or cancel another customer's booking, or take payment."""


def create_specialist_agents(
    model: BaseChatModel | None = None,
    mode: str = "customer",
    *,
    middleware: tuple[AgentMiddleware, ...] = (),
    allow_booking_writes: bool = True,
) -> dict[str, Any]:
    """Build the specialists with a support mode selected by the application."""
    support_tool = _make_support_tool(mode)
    shared_model = model if model is not None else specialist_model()
    booking_tools = [find_free_slots, get_repair_status, ask_human]
    booking_prompt = BOOKING_PROMPT
    booking_middleware = middleware
    if allow_booking_writes:
        booking_tools.insert(2, create_booking)
        booking_middleware = (HumanInTheLoopMiddleware(
            interrupt_on={
                "create_booking": {
                    "allowed_decisions": ["approve", "edit", "reject"],
                    "description": _approval_description,
                },
            },
        ), *middleware)
    else:
        booking_prompt += " Staff must complete new bookings. Do not claim a booking was made."
    return {
        "support": create_agent(
            shared_model,
            [support_tool, ask_human],
            system_prompt=SUPPORT_PROMPT,
            middleware=middleware,
            name="support_agent",
        ),
        "quote": create_agent(
            shared_model,
            [get_price, quote_calculator],
            system_prompt=QUOTE_PROMPT,
            middleware=(*middleware, QuoteOutput()),
            name="quote_agent",
        ),
        "booking": create_agent(
            shared_model,
            booking_tools,
            system_prompt=booking_prompt,
            middleware=booking_middleware,
            name="booking_agent",
        ),
    }
