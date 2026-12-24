import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fixit import store
from fixit.tools import (BookingTimeout, ask_human, create_booking, find_booking_by_key,
                         find_free_slots, get_price, get_repair_status, quote_calculator,
                         warm_support_retrieval)

GOOD = dict(customer_name="Test User", phone="0400 999 000", device="Dell Latitude 3520",
            service="laptop_battery", idempotency_key="k-1")


def first_free(kind="dropoff"):
    return find_free_slots(kind, date_from="2026-12-29")["slots"][0]["slot_id"]


@pytest.mark.parametrize("use_rerank", [False, True])
def test_warm_support_uses_week_two_warm_up_once(monkeypatch, use_rerank):
    retriever = Mock(config=SimpleNamespace(USE_RERANK=use_rerank))
    monkeypatch.setitem(sys.modules, "retrieve", retriever)

    warm_support_retrieval()

    retriever.warm_up.assert_called_once_with()
    if use_rerank:
        retriever.get_reranker.assert_not_called()
    else:
        retriever.get_reranker.return_value.predict.assert_called_once_with([("warm up", "warm up")])


# --- get_price / quote ---------------------------------------------------------------
def test_price_by_words():
    r = get_price("laptop screen")
    assert r["ok"] and any(m["key"] == "laptop_screen" and m["price"] == 189 for m in r["matches"])


def test_price_unknown_gives_hint():
    r = get_price("teleporter repair")
    assert not r["ok"] and "diagnosis" in r["hint"]


def test_quote_adds_up_and_reports_unknown():
    r = quote_calculator(["laptop_screen", "diagnosis", "made_up"])
    assert r["ok"] and r["total"] == 189 + 49 and r["unknown_items"] == ["made_up"]


def test_quote_empty():
    assert not quote_calculator([])["ok"]


# --- slots ---------------------------------------------------------------------------
def test_free_slots_skip_booked_sundays_and_holiday():
    r = find_free_slots("dropoff", date_from="2026-12-29", limit=100)
    ids = {s["slot_id"] for s in r["slots"]}
    assert "S-0001" not in ids                       # booked by FX-1001
    assert all(s["date"] not in ("2027-01-01", "2027-01-03") for s in r["slots"])


def test_free_slots_bad_input():
    assert not find_free_slots("teleport")["ok"]
    assert not find_free_slots(date_from="next tuesday")["ok"]


# --- status (privacy) ----------------------------------------------------------------
def test_status_with_right_phone():
    r = get_repair_status("fx-1002", "0400111202")
    assert r["ok"] and r["status"] == "waiting_parts"


def test_status_wrong_phone_looks_like_not_found():
    wrong = get_repair_status("FX-1002", "0400 000 000")
    missing = get_repair_status("FX-9999", "0400 111 202")
    assert not wrong["ok"] and wrong["error"] == missing["error"]


# --- create_booking ------------------------------------------------------------------
def test_create_booking_happy_path():
    slot = first_free()
    before = store.load("bookings")
    r = create_booking(slot_id=slot, **GOOD)
    bookings = store.load("bookings")
    assert r["ok"] and r["ref"] == bookings[-1]["ref"] and r["price"] == 139
    assert bookings[:-1] == before
    assert next(s for s in store.load("slots") if s["slot_id"] == slot)["booked_by"] == r["ref"]


def test_same_key_never_double_books():
    slot = first_free()
    initial_count = len(store.load("bookings"))
    a = create_booking(slot_id=slot, **GOOD)
    b = create_booking(slot_id=slot, **GOOD)
    assert b["already_existed"] and a["ref"] == b["ref"]
    assert len(store.load("bookings")) == initial_count + 1


def test_timeout_then_check_before_retry(monkeypatch):
    """The write succeeds but the reply is lost. Checking by key finds it: no second booking."""
    slot = first_free()
    before = store.load("bookings")
    monkeypatch.setenv("FIXIT_SIMULATE_TIMEOUT", "1")
    with pytest.raises(BookingTimeout):
        create_booking(slot_id=slot, **GOOD)
    monkeypatch.delenv("FIXIT_SIMULATE_TIMEOUT")
    saved = find_booking_by_key("k-1")
    assert saved == store.load("bookings")[-1]
    retry = create_booking(slot_id=slot, **GOOD)
    assert retry["already_existed"] and retry["ref"] == saved["ref"]
    assert store.load("bookings") == [*before, saved]


def test_taken_slot_rejected():
    r = create_booking(slot_id="S-0001", **GOOD)
    assert not r["ok"] and "taken" in r["error"]


@pytest.mark.parametrize("bad", [dict(service="nope"), dict(phone="12"), dict(customer_name=" ")])
def test_create_booking_validation(bad):
    args = {**GOOD, **bad, "idempotency_key": "k-bad"}
    assert not create_booking(slot_id=first_free(), **args)["ok"]


def test_ask_human():
    assert ask_human("Refund request", "refunds go to staff")["handoff"]
