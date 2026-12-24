"""The 7 FixIt tools as plain Python functions (step 1).

Step 2 wraps them with LangChain @tool for the agents. Rules from DESIGN.md:
  * Tools are shaped around what a person wants ("book a repair"), not around raw API calls.
  * Prices come ONLY from PRICE_LIST (the Week 2 list). The LLM never invents prices.
  * get_repair_status checks the phone number, so nobody sees another customer's booking.
  * create_booking is the only WRITE tool. The graph puts a human approval in front of it (step 4).
    It is idempotent: the same idempotency_key never creates a second booking.
  * Errors come back as {"ok": False, "error": ..., "hint": ...} so the agent can recover.

R = read only, W = changes data.
"""
from __future__ import annotations

import re
import sys
from datetime import date, datetime
from pathlib import Path
from threading import Lock

from fixit import store

# Reuse the Week 2 price list and quote calculator (single source of truth for prices).
RAG_DIR = Path(__file__).resolve().parents[3] / "Week-TWO" / "rag-engine"
if str(RAG_DIR) not in sys.path:
    sys.path.append(str(RAG_DIR))
from tools import PRICE_LIST, quote_calculator as _week2_quote  # noqa: E402

BOOKABLE_STATUSES = {"booked"}
STATUS_TEXT = {
    "booked": "Booked. We are expecting your device at the booked time.",
    "in_repair": "Your device is with a technician now.",
    "waiting_parts": "We are waiting for parts to arrive.",
    "ready": "Ready to collect during opening hours.",
    "collected": "Collected. Thank you!",
}


def _err(error: str, hint: str = "") -> dict:
    return {"ok": False, "error": error, "hint": hint}


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


# 1. R ---------------------------------------------------------------------------------
def warm_support_retrieval() -> None:
    """Prime the Week 2 retriever before starting timed FixIt turns."""
    import retrieve

    retrieve.warm_up()
    if not retrieve.config.USE_RERANK:
        # FixIt uses retrieve()'s reranking default even when Week 2's app disables it.
        retrieve.get_reranker().predict([("warm up", "warm up")])


def search_support_docs(question: str, mode: str = "customer") -> dict:
    """Search FAQs, past tickets and laptop manuals (Week 2 hybrid RAG).
    Customers only see public documents; staff also see internal tickets."""
    try:
        from retrieve import retrieve  # heavy import: loads embeddings on first call
    except Exception as e:  # noqa: BLE001
        return _err(f"search unavailable: {e}", "Answer that you cannot look this up right now.")
    if mode not in ("customer", "staff"):
        return _err(f"unknown mode {mode!r}", "Use 'customer' or 'staff'.")
    result = retrieve(question, mode=mode)
    chunks = [
        {"id": hit.doc_id, "text": hit.doc.page_content}
        for hit in result.final
        if mode == "staff" or hit.doc.metadata.get("audience") == "public"
    ]
    if not chunks:
        return _err("no matching documents", "Say you could not find it and offer a human.")
    return {"ok": True, "chunks": chunks, "ids": [c["id"] for c in chunks]}


# 2. R ---------------------------------------------------------------------------------
def get_price(service: str) -> dict:
    """Look up the price of ONE service by name or key, e.g. 'laptop screen' or 'laptop_screen'."""
    q = service.strip().lower().replace("-", " ").replace("_", " ")
    if not q:
        return _err("empty service name")
    words = q.split()
    matches = []
    for key, (price, starts_at, faq, name) in PRICE_LIST.items():
        hay = f"{key.replace('_', ' ')} {name.lower()}"
        if q == key.replace("_", " ") or all(w in hay for w in words):
            matches.append({"key": key, "name": name, "price": price,
                            "starts_at": starts_at, "source": faq})
    if not matches:
        return _err(f"no price for {service!r}",
                    "Ask what is wrong with the device, or offer a $49 diagnosis (FAQ-07).")
    return {"ok": True, "matches": matches, "currency": "AUD incl. GST"}


# 3. R ---------------------------------------------------------------------------------
def quote_calculator(items: list[str]) -> dict:
    """Add up two or more services by key. Pass one chosen key per requested service, excluding other variants. Code does the arithmetic, never the model."""
    if not items:
        return _err("no items given", "Use get_price first to find the service keys.")
    q = _week2_quote(items)
    if not q["lines"]:
        return _err(f"none of these are priced: {q['unknown_items']}", "Use get_price to find keys.")
    return {"ok": True, **q}


def format_multi_service_quote(quote: dict, items: list[str]) -> str:
    """Render a complete calculator result with its selected variants and sources."""
    rows = []
    if "laptop_screen" in items:
        rows.append("The screen quote uses a standard laptop screen (non-touchscreen).")
        rows.append("")
    for line in quote["lines"]:
        prefix = "from " if line["starts_at"] else ""
        rows.append(f"- {line['item']}: {prefix}${line['price']} AUD incl. GST [{line['source']}]")
    prefix = "from " if quote["total_is_minimum"] else ""
    sources = " ".join(f"[{source}]" for source in quote["sources"])
    rows.extend(("", f"**Total: {prefix}${quote['total']} AUD incl. GST** {sources}"))
    return "\n".join(rows)


# 4. R ---------------------------------------------------------------------------------
def find_free_slots(kind: str = "dropoff", date_from: str | None = None, limit: int = 5) -> dict:
    """Free appointment slots from date_from (YYYY-MM-DD, default today). kind: dropoff | onsite."""
    if kind not in ("dropoff", "onsite"):
        return _err(f"unknown kind {kind!r}", "Use 'dropoff' or 'onsite'.")
    try:
        start = date.fromisoformat(date_from) if date_from else date.today()
    except ValueError:
        return _err(f"bad date {date_from!r}", "Ask the customer for a date like 2027-01-05.")
    free = [s for s in store.load("slots")
            if s["kind"] == kind and s["booked_by"] is None and date.fromisoformat(s["date"]) >= start]
    free.sort(key=lambda s: (s["date"], s["time"]))
    if not free:
        return _err("no free slots", "Offer to put the customer on the waiting list (hand off to staff).")
    keep = ("slot_id", "date", "time", "kind", "technician")
    return {"ok": True, "slots": [{k: s[k] for k in keep} for s in free[:max(1, limit)]]}


# 5. R ---------------------------------------------------------------------------------
def get_repair_status(booking_ref: str, phone: str) -> dict:
    """Status of a booking. Needs the booking reference AND the phone number on the booking."""
    ref = (booking_ref or "").strip().upper()
    match = next((b for b in store.load("bookings") if b["ref"] == ref), None)
    # Same message for "not found" and "wrong phone", so nobody can probe other bookings.
    if match is None or _digits(match["phone"])[-4:] != _digits(phone)[-4:] or len(_digits(phone)) < 4:
        return _err("booking not found for that reference and phone",
                    "Ask the customer to check the reference (FX-xxxx) and phone number.")
    return {"ok": True, "ref": match["ref"], "device": match["device"], "status": match["status"],
            "status_text": STATUS_TEXT.get(match["status"], match["status"])}


# 6. W ---------------------------------------------------------------------------------
class BookingTimeout(Exception):
    """Simulated network timeout (used by tests and the failure demo)."""


_BOOKING_LOCK = Lock()


def create_booking(customer_name: str, phone: str, device: str, service: str,
                   slot_id: str, idempotency_key: str) -> dict:
    """WRITE: book a repair slot. Only call AFTER the human approved the summary.
    The same idempotency_key returns the existing booking instead of making a second one."""
    with _BOOKING_LOCK:
        return _create_booking(customer_name, phone, device, service, slot_id, idempotency_key)


def _create_booking(customer_name: str, phone: str, device: str, service: str,
                    slot_id: str, idempotency_key: str) -> dict:
    bookings, slots = store.load("bookings"), store.load("slots")

    existing = next((b for b in bookings if b["idempotency_key"] == idempotency_key), None)
    if existing:
        return {"ok": True, "ref": existing["ref"], "already_existed": True}

    if not customer_name.strip() or len(_digits(phone)) < 8:
        return _err("missing name or phone", "Ask the customer for their name and mobile number.")
    if service not in PRICE_LIST:
        return _err(f"unknown service {service!r}", "Use get_price to find the service key.")
    slot = next((s for s in slots if s["slot_id"] == slot_id), None)
    if slot is None:
        return _err(f"unknown slot {slot_id!r}", "Call find_free_slots again.")
    if slot["booked_by"] is not None:
        return _err("slot already taken", "Call find_free_slots and offer another time.")

    ref = f"FX-{max(int(b['ref'][3:]) for b in bookings) + 1}" if bookings else "FX-1001"
    bookings.append({"ref": ref, "customer_name": customer_name.strip(), "phone": phone,
                     "device": device, "service": service, "slot_id": slot_id, "status": "booked",
                     "idempotency_key": idempotency_key,
                     "created_at": datetime.now().isoformat(timespec="seconds")})
    slot["booked_by"] = ref
    store.save("slots", slots)
    store.save("bookings", bookings)

    # Failure injection: the write succeeded but the reply is "lost" (like a network timeout).
    if store.simulate_booking_timeout():
        raise BookingTimeout("booking service did not answer in time")
    price, starts_at, faq, name = PRICE_LIST[service]
    return {"ok": True, "ref": ref, "already_existed": False, "slot": {k: slot[k] for k in ("date", "time", "kind")},
            "service": name, "price": price, "starts_at": starts_at, "source": faq}


def find_booking_by_key(idempotency_key: str) -> dict | None:
    """Used after a timeout: did the booking actually get created? (check before retrying)."""
    return next((b for b in store.load("bookings") if b["idempotency_key"] == idempotency_key), None)


# 7. Human ------------------------------------------------------------------------------
def ask_human(question: str, reason: str = "") -> dict:
    """Hand off to a person (staff, or the customer for missing details).
    Provide the question you need answered and optionally explain why."""
    return {"ok": True, "handoff": True, "question": question, "reason": reason}


ALL_TOOLS = [search_support_docs, get_price, quote_calculator, find_free_slots,
             get_repair_status, create_booking, ask_human]
