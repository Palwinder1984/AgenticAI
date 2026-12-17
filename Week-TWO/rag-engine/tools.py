"""Deterministic tools. The LLM chooses WHICH items; code does the arithmetic.

quote_calculator: total "starts at" price for two or more services, with the FAQ that states
each price, so the answer can cite them. Prices copied from corpora/support/faqs.md.
(Lecture slide 15: "a calculator performs the arithmetic once the correct inputs are known".)
"""
from __future__ import annotations

from typing import Literal

# item -> (price in AUD incl. GST, "starts at"?, FAQ that states it, readable name)
PRICE_LIST: dict[str, tuple[int, bool, str, str]] = {
    "diagnosis":               (49,  False, "FAQ-07", "diagnosis"),
    "laptop_screen":           (189, True,  "FAQ-08", "laptop screen replacement"),
    "laptop_screen_touch":     (289, True,  "FAQ-08", "touchscreen / high-res laptop screen"),
    "phone_screen_android":    (129, True,  "FAQ-09", "Android phone screen"),
    "phone_screen_iphone":     (169, True,  "FAQ-09", "iPhone screen"),
    "phone_screen_oled":       (249, True,  "FAQ-09", "OLED flagship phone screen"),
    "laptop_battery":          (139, True,  "FAQ-10", "laptop battery replacement"),
    "phone_battery":           (89,  True,  "FAQ-10", "phone battery replacement"),
    "virus_removal":           (119, False, "FAQ-11", "virus and malware removal"),
    "windows_reinstall":       (149, False, "FAQ-12", "Windows reinstall"),
    "backup_and_restore":      (49,  False, "FAQ-12", "data backup and restore"),
    "data_recovery_working":   (149, False, "FAQ-13", "data recovery (working drive)"),
    "data_recovery_damaged":   (399, True,  "FAQ-13", "data recovery (failed/damaged drive)"),
    "onsite_callout":          (99,  False, "FAQ-15", "onsite call-out (first 30 min)"),
    "internal_cleaning":       (89,  False, "FAQ-22", "internal cleaning"),
    "tune_up":                 (99,  False, "FAQ-24", "tune-up"),
    "ram_upgrade":             (89,  True,  "FAQ-25", "RAM upgrade"),
    "ssd_upgrade":             (179, True,  "FAQ-25", "SSD upgrade"),
    "keyboard_replacement":    (149, True,  "FAQ-26", "keyboard replacement"),
    "liquid_damage_assessment": (79, False, "FAQ-28", "liquid damage assessment"),
    "charging_port":           (99,  True,  "FAQ-31", "charging port replacement"),
    "phone_data_transfer":     (59,  False, "FAQ-32", "phone-to-phone data transfer"),
    "backup_before_repair":    (49,  False, "FAQ-33", "backup before repair"),
    "secure_wipe":             (59,  False, "FAQ-37", "secure data wipe"),
    "home_wifi_setup":         (149, False, "FAQ-39", "home Wi-Fi setup"),
    "printer_setup":           (79,  False, "FAQ-42", "printer setup (in store)"),
}

Item = Literal[tuple(PRICE_LIST)]   # the router may only pick from this list


# Adds up repair prices from the fixed price list (the LLM never invents prices).
def quote_calculator(items: list[str]) -> dict:
    """Return the total and a line per item. Unknown items are reported, never priced."""
    lines, unknown, total, starts_at = [], [], 0, False
    for item in items:
        if item not in PRICE_LIST:
            unknown.append(item)
            continue
        price, from_, faq, name = PRICE_LIST[item]
        total += price
        starts_at |= from_
        lines.append({"item": name, "price": price, "starts_at": from_, "source": faq})
    return {"lines": lines, "total": total, "total_is_minimum": starts_at,
            "unknown_items": unknown, "sources": sorted({l["source"] for l in lines})}


# Turns the quote into text for the prompt.
def format_quote(q: dict) -> str:
    """Text for the <tool_result> block of the prompt."""
    if not q["lines"]:
        return "No priced items recognised."
    rows = [f"- {l['item']}: {'from ' if l['starts_at'] else ''}${l['price']} [{l['source']}]"
            for l in q["lines"]]
    total = f"{'from ' if q['total_is_minimum'] else ''}${q['total']}"
    rows.append(f"TOTAL: {total} AUD incl. GST (calculated by quote_calculator)")
    if q["unknown_items"]:
        rows.append(f"Not priced (not in price list): {', '.join(q['unknown_items'])}")
    return "\n".join(rows)
