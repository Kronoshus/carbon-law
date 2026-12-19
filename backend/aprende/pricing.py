"""Pricing engine for Aprende y Planea."""
import calendar
import json

import db


def load_settings(key="pricing"):
    rows = db.query("SELECT value_json FROM settings WHERE key = ?", (key,))
    if not rows:
        return None
    return json.loads(rows[0][0])  # raises on bad JSON


DOC_CODES = {"will", "trust", "poa", "ahcd"}
PLAN_PAYMENTS = 4       # the payment plan (Kevin, 2026-12-18): 4 payments, one every 3 months
PLAN_MONTHS = 3
DISCOUNTED = "will"     # the firm (Kevin, 2026-12-18): lesson and «Sus datos» discounts lower the will's price only


def quote(settings, facts, codes, earned=None):
    """settings: the `pricing` setting; facts: the journey's facts; codes: document codes;
    earned: {(document, event): cents} recorded when each discount was earned (it keeps that amount).
    Only the will is discounted: a discount set for another document is ignored, and a package has its own price with
    no discount (its items show their base prices)."""
    settings = settings or {}
    base = settings.get("base") or {}
    packages = settings.get("packages") or {}
    discounts_cfg = settings.get("discounts") or {}
    currency = settings.get("currency", "USD")
    test_mode = settings.get("test_mode", True)
    placeholders = set(settings.get("placeholder_codes") or [])

    earned = earned or {}

    items = []
    total = 0

    # package: a key "will,poa" matches exactly that set of documents
    package = next((v for k, v in packages.items() if frozenset(k.split(",")) == frozenset(codes)), None)

    for code in codes:
        base_price = int(base.get(code, 0) or 0)

        cfg = (discounts_cfg.get(code) if code == DISCOUNTED and package is None else None) or {}
        amount = int(cfg.get("amount", 0) or 0)
        events = list(cfg.get("events") or [])
        floor = cfg.get("floor")

        discount_list = []
        steps = []                    # every discount step, earned or not, with what it takes off (the price card's text)
        subtotal_discount = 0
        for ev in events:
            locked = earned.get((code, ev))
            amt = amount if locked is None else int(locked)
            steps.append({"event": ev, "amount": amt})
            if ev in facts:
                discount_list.append({"event": ev, "amount": amt})
                subtotal_discount += amt

        price = base_price - subtotal_discount
        if floor is not None:
            price = max(price, floor)
        price = int(price)

        items.append({
            "code": code,
            "base": base_price,
            "discounts": discount_list,
            "steps": steps,
            "price": price,
            "placeholder": bool(code in placeholders),
        })
        total += price

    if isinstance(package, dict) and "price" in package:
        total = int(package["price"])

    return {
        "items": items,
        "package": package,
        "total": total,
        "currency": currency,
        "test_mode": test_mode,
    }


def installments(total):
    """The plan's payments for a total (after discounts): equal parts, the last one absorbs the cents."""
    part = int(total) // PLAN_PAYMENTS
    return [part] * (PLAN_PAYMENTS - 1) + [int(total) - part * (PLAN_PAYMENTS - 1)]


def add_months(day, months):
    """The same day `months` later, or the month's last day (Stripe bills a subscription the same way)."""
    y, m = divmod(day.month - 1 + months, 12)
    y, m = day.year + y, m + 1
    return day.replace(year=y, month=m, day=min(day.day, calendar.monthrange(y, m)[1]))


def plan(amounts, start):
    """Each payment with its date: the first on `start` (a date), the others every PLAN_MONTHS months."""
    return [{"amount": a, "due": add_months(start, i * PLAN_MONTHS).isoformat()} for i, a in enumerate(amounts)]
