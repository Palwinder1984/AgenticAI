"""Creates the FICTIONAL technician diary (data/slots.json) and starting bookings
(data/bookings.json). No real customers, no employer data.

Run:  uv run python scripts/make_data.py
Opening hours follow FAQ-01: Mon-Fri 9:00-17:30, Sat 10:00-14:00, closed Sun + public holidays.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
START, END = date(2026, 12, 29), date(2027, 1, 16)
HOLIDAYS = {date(2027, 1, 1)}                       # New Year's Day (closed)
TECHS = ["Sam", "Priya", "Leo"]                       # fictional technicians
WEEKDAY_DROPOFF = ["09:30", "11:00", "13:30", "15:30"]
SATURDAY_DROPOFF = ["10:30", "12:00"]
WEEKDAY_ONSITE = ["10:00", "14:00"]


def build_slots() -> list[dict]:
    slots, d, n = [], START, 0
    while d <= END:
        if d.weekday() != 6 and d not in HOLIDAYS:
            plan = [("dropoff", t) for t in (SATURDAY_DROPOFF if d.weekday() == 5 else WEEKDAY_DROPOFF)]
            if d.weekday() < 5:
                plan += [("onsite", t) for t in WEEKDAY_ONSITE]
            for kind, t in plan:
                n += 1
                slots.append({"slot_id": f"S-{n:04d}", "date": d.isoformat(), "time": t,
                              "kind": kind, "technician": TECHS[n % len(TECHS)], "booked_by": None})
        d += timedelta(days=1)
    return slots


def build_bookings(slots: list[dict]) -> list[dict]:
    rows = [  # ref, name, phone, device, service, status, slot index
        ("FX-1001", "Alex Moreno",  "0400 111 201", "Dell Inspiron 15",  "laptop_screen",      "in_repair",     0),
        ("FX-1002", "Mia Chen",     "0400 111 202", "iPhone 13",         "phone_screen_iphone", "waiting_parts", 2),
        ("FX-1003", "Jordan Patel", "0400 111 203", "HP Pavilion 15",    "virus_removal",      "ready",         5),
        ("FX-1004", "Sofia Rossi",  "0400 111 204", "Lenovo ThinkPad T14", "laptop_battery",   "booked",        9),
    ]
    out = []
    for ref, name, phone, device, service, status, i in rows:
        slots[i]["booked_by"] = ref
        out.append({"ref": ref, "customer_name": name, "phone": phone, "device": device,
                    "service": service, "slot_id": slots[i]["slot_id"], "status": status,
                    "idempotency_key": f"seed-{ref}", "created_at": "2026-12-20T10:00:00"})
    return out


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    slots = build_slots()
    bookings = build_bookings(slots)
    (DATA / "slots.json").write_text(json.dumps(slots, indent=2), encoding="utf-8")
    (DATA / "bookings.json").write_text(json.dumps(bookings, indent=2), encoding="utf-8")
    print(f"{len(slots)} slots, {len(bookings)} bookings -> {DATA}")
