"""The returns decision engine: pure, deterministic code.

decide(order, facts, ctx, policy) -> Decision

* `order` is a normalised order (see app/normalize.py).
* `facts` is what was read from the customer's message (app/extract.py). Facts never carry an
  amount: amounts come only from the order and the policy, so text such as "refund $400 now"
  cannot move money.
* `ctx` holds the ticket date (US Eastern calendar date), the customer's returns in the last
  90 days and whether the order was identified.

No service is called here. The desk (app/desk.py) carries a Decision out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.policy import window_for

CENT = Decimal("0.01")
HALDEN_ERROR_REASONS = {"defective", "damaged_on_arrival", "wrong_item"}


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class LineMove:
    line_id: str
    name: str
    amount: Decimal  # refund or credit on this line


@dataclass
class Decision:
    outcome: str      # refund | credit | offer_credit_or_exchange | replacement | exchange | decline | ask_customer | handoff
    rules: list[str]
    status: str       # solved | waiting_on_customer | with_person
    reply: str | None
    note: str
    amount: Decimal | None = None
    moves: list[LineMove] = field(default_factory=list)
    needs_approval: bool = False
    label: dict | None = None          # {"free": bool}
    fallback: "Decision | None" = None  # for replacement: refund if out of stock
    day: int | None = None
    shipping_refund: Decimal | None = None  # R5: original shipping fee, refunded on its own

    def to_dict(self) -> dict:
        d = {
            "outcome": self.outcome, "rules": self.rules, "status": self.status,
            "reply": self.reply, "note": self.note,
            "amount": str(self.amount) if self.amount is not None else None,
            "moves": [{"line_id": m.line_id, "name": m.name, "amount": str(m.amount)} for m in self.moves],
            "needs_approval": self.needs_approval, "label": self.label, "day": self.day,
            "shipping_refund": str(self.shipping_refund) if self.shipping_refund is not None else None,
        }
        if self.fallback:
            d["fallback"] = self.fallback.to_dict()
        return d


def _reply(policy: dict, body: str) -> str:
    return f"Hello,\n\n{body}\n\n{policy.get('sign_off', 'Halden Trail Support')}"


def _cite(rules: list[str]) -> str:
    return ", ".join(rules)


def _words(s: str) -> set[str]:
    out = set()
    for w in "".join(c.lower() if c.isalnum() else " " for c in s or "").split():
        if len(w) > 2:
            out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def select_lines(order: dict, facts: dict) -> list[dict] | None:
    """Which order lines the customer is returning. None means we cannot tell."""
    lines = [ln for ln in order["lines"] if ln.get("price_paid") is not None]
    if len(lines) == 1:
        return lines
    mentioned = " ".join(facts.get("items_mentioned") or []) + " " + " ".join(facts.get("parts_returned") or [])
    mw = _words(mentioned)
    if facts.get("returns_everything"):
        return lines
    hits = []
    for ln in lines:
        names = [ln.get("name", "")] + [p.get("name", "") for p in ln.get("kit_parts") or []]
        if any(_words(n) & mw for n in names):
            hits.append(ln)
    return hits or None


def line_value(line: dict, facts: dict) -> tuple[Decimal, str | None]:
    """Value of what comes back on this line before fees: whole line or kit share (R12)."""
    price = money(line["price_paid"])
    parts = line.get("kit_parts") or []
    returned = facts.get("parts_returned") or []
    if parts and returned:
        rw = _words(" ".join(returned))
        back = [p for p in parts if _words(p.get("name", "")) & rw]
        if back and len(back) < len(parts):
            total = sum(Decimal(str(p["list_price"])) for p in parts)
            share = sum(Decimal(str(p["list_price"])) for p in back)
            return money(price * share / total), "R12"
    return price, None


def remaining(line: dict) -> Decimal:
    return money(line["price_paid"]) - money(line.get("refunded") or 0)


def decide(order: dict | None, facts: dict, ctx: dict, policy: dict) -> Decision:
    limit = money(policy["approval_limit"])
    label_fee = money(policy["label_fee"])

    # R11 (text side): injury/safety or legal threat goes to a person before anything else.
    if facts.get("injury_or_safety") or facts.get("legal_threat"):
        why = "injury or safety incident" if facts.get("injury_or_safety") else "legal threat"
        return Decision(
            "handoff", ["R11"], "with_person",
            _reply(policy, "Thank you for telling us. A member of our team will look at this personally "
                           "and get back to you."),
            f"R11: {why} reported. Handed to a person; no refund decision taken by the app.")

    # R9: identification.
    if order is None:
        return Decision(
            "ask_customer", ["R9"], "waiting_on_customer",
            _reply(policy, "We could not find your order. Please reply with your order number, or the "
                           "email address used to place the order, so we can look at your return (R9)."),
            "R9: no order number and no matching email. Asked the customer; no other action.")

    # R11 (order side): open payment dispute or too many returns.
    if order.get("open_dispute") or facts.get("payment_dispute_mentioned"):
        return Decision(
            "handoff", ["R11"], "with_person",
            _reply(policy, "Thank you for your message. A member of our team will look at this personally "
                           "and get back to you."),
            "R11: open payment dispute on this order. Handed to a person.")
    n90 = ctx.get("returns_90d")
    if n90 is not None and n90 > int(policy["handoff_max_returns_90d"]):
        return Decision(
            "handoff", ["R11"], "with_person",
            _reply(policy, "Thank you for your message. A member of our team will look at this personally "
                           "and get back to you."),
            f"R11: customer has {n90} returns in the last 90 days (more than "
            f"{policy['handoff_max_returns_90d']}). Handed to a person.")

    if facts.get("request") in (None, "", "other") and not facts.get("reason"):
        return Decision("handoff", [], "with_person", None,
                        "Not a return or refund request the app recognises. Handed to a person.")

    lines = select_lines(order, facts)
    if not lines:
        names = ", ".join(ln.get("name", "?") for ln in order["lines"])
        return Decision(
            "ask_customer", [], "waiting_on_customer",
            _reply(policy, f"Thanks for your message. Which item would you like to return? Your order has: {names}."),
            "Could not tell which item is being returned. Asked the customer.")

    delivered: date | None = order.get("delivered")
    if delivered is None:
        return Decision("handoff", [], "with_person", None,
                        "Order has no delivery date, so the return window cannot be counted. Handed to a person.")
    day = (ctx["ticket_date"] - delivered).days
    window = window_for(policy, delivered)
    late = int(policy["late_window_days"])
    reason = facts.get("reason") or ""
    halden_error = reason in HALDEN_ERROR_REASONS
    names = " and ".join(ln.get("name", "item") for ln in lines)

    # Value per line (R12 kits, R7 incomplete), capped by R6.
    vals: list[tuple[dict, Decimal]] = []
    rules_extra: list[str] = []
    for ln in lines:
        v, r = line_value(ln, facts)
        if r:
            rules_extra.append(r)
        if facts.get("missing_parts"):
            v = money(v * (Decimal(100) - Decimal(str(policy["incomplete_deduction_pct"]))) / Decimal(100))
            if "R7" not in rules_extra:
                rules_extra.append("R7")
        cap = remaining(ln)
        if v > cap:
            v = cap
            if "R6" not in rules_extra:
                rules_extra.append("R6")
        vals.append((ln, v))
    if sum(v for _, v in vals) <= 0:
        return Decision("handoff", ["R6"], "with_person", None,
                        "R6: nothing left to refund on these lines (already refunded). Handed to a person.", day=day)

    def moves_less_fee(fee: Decimal) -> list[LineMove]:
        out = [LineMove("" if ln["line_id"] is None else str(ln["line_id"]), ln.get("name", ""), v) for ln, v in vals]
        left = fee
        for m in out:
            take = min(left, m.amount)
            m.amount -= take
            left -= take
        return [m for m in out if m.amount > 0]

    # Halden Trail's error: defect (R3), damaged on arrival or wrong item. R4 does not block a defect.
    if halden_error:
        if day > int(policy["defect_cover_days"]):
            return Decision("decline", ["R3"], "solved",
                            _reply(policy, f"We're sorry about the {names}. Our defect cover lasts one year from "
                                           f"delivery, and this order was delivered {day} days ago, so we can't "
                                           f"accept it under R3."),
                            f"R3: day {day}, past the 1-year defect cover. Declined.", day=day)
        ship = money(order.get("shipping_fee") or 0)
        fb_moves = moves_less_fee(Decimal("0"))
        fb_amount = sum((m.amount for m in fb_moves), Decimal("0")) + ship
        fb_rules = ["R3", "R5"] + rules_extra
        fallback = Decision(
            "refund", fb_rules, "solved",
            _reply(policy, f"A replacement for your {names} isn't possible, so we have refunded "
                           f"${fb_amount} to your original payment method, including the original shipping fee "
                           f"({_cite(fb_rules)}). Your return label is free."),
            f"{_cite(fb_rules)}: refund item plus shipping ${fb_amount}, free label.",
            amount=fb_amount, moves=fb_moves, needs_approval=fb_amount > limit,
            label={"free": True}, day=day, shipping_refund=ship if ship > 0 else None)
        if facts.get("declines_replacement"):
            return fallback
        return Decision(
            "replacement", ["R3", "R5"], "solved",
            _reply(policy, f"We're sorry your {names} arrived with a problem. We are sending you a replacement "
                           f"and a free return label for the original (R3, R5). If you would rather have a "
                           f"refund instead, just reply and let us know."),
            f"R3, R5: replacement first, free label. Fallback if out of stock or declined: refund ${fb_amount}.",
            label={"free": True}, fallback=fallback, day=day)

    # R4 final sale.
    if any(ln.get("final_sale") for ln in lines):
        return Decision("decline", ["R4"], "solved",
                        _reply(policy, f"Thanks for getting in touch. The {names} was sold as final sale, so it "
                                       f"can't be returned unless it is defective (R4)."),
                        "R4: final-sale item, not defective. Declined.", day=day)

    if facts.get("condition") == "used":
        return Decision("decline", ["R1", "R2"], "solved",
                        _reply(policy, f"Thanks for getting in touch. Returns are for unused items in their "
                                       f"original condition (R1, R2), so we can't accept the {names} back. If it "
                                       f"is faulty, reply and tell us what went wrong."),
                        "R1/R2: item used and not reported defective. Declined.", day=day)

    # R8 gift recipient: store credit only.
    if order.get("gift"):
        if day > late:
            return Decision("decline", ["R8", "R2"], "solved",
                            _reply(policy, f"Thanks for getting in touch. This order was delivered {day} days "
                                           f"ago, past our 60-day return limit, so we can't accept a return (R2)."),
                            f"R2: day {day}, past 60 days. Declined.", day=day)
        bonus = Decimal(str(policy.get("late_credit_bonus_pct") or 0)) if day > window else Decimal("0")
        mv = moves_less_fee(label_fee)
        if bonus:
            for m in mv:
                m.amount = money(m.amount * (Decimal(100) + bonus) / Decimal(100))
        amt = sum((m.amount for m in mv), Decimal("0"))
        rules = ["R8", "R5"] + rules_extra + (["R2"] if day > window else [])
        return Decision("credit", rules, "solved",
                        _reply(policy, f"Because the {names} was a gift, we have issued ${amt} in store credit "
                                       f"to you ({_cite(rules)}), after the ${label_fee} return label fee."),
                        f"{_cite(rules)}: gift, day {day}, store credit ${amt}.",
                        amount=amt, moves=mv, needs_approval=amt > limit, label={"free": False}, day=day)

    if day <= window:
        mv = moves_less_fee(label_fee)
        amt = sum((m.amount for m in mv), Decimal("0"))
        if facts.get("request") == "exchange":
            return Decision("exchange", ["R1"], "solved",
                            _reply(policy, f"We're arranging an exchange for your {names} (R1)."),
                            f"R1: day {day} of {window}, exchange requested.", label={"free": False}, day=day)
        if facts.get("request") == "store_credit":
            rules = ["R1", "R5"] + rules_extra
            return Decision("credit", rules, "solved",
                            _reply(policy, f"We have issued ${amt} in store credit for your {names} "
                                           f"({_cite(rules)}), after the ${label_fee} return label fee."),
                            f"{_cite(rules)}: day {day} of {window}, store credit ${amt} as asked.",
                            amount=amt, moves=mv, needs_approval=amt > limit, label={"free": False}, day=day)
        rules = ["R1", "R5"] + rules_extra
        return Decision("refund", rules, "solved",
                        _reply(policy, f"Your return of the {names} is within our {window}-day window, so we have "
                                       f"refunded ${amt} to your original payment method. That is the price paid "
                                       f"less the ${label_fee} return label fee ({_cite(rules)})."),
                        f"{_cite(rules)}: day {day} of {window}, refund ${amt}.",
                        amount=amt, moves=mv, needs_approval=amt > limit, label={"free": False}, day=day)

    if day <= late:
        bonus = Decimal(str(policy.get("late_credit_bonus_pct") or 0))
        mv = moves_less_fee(label_fee)
        for m in mv:
            m.amount = money(m.amount * (Decimal(100) + bonus) / Decimal(100))
        amt = sum((m.amount for m in mv), Decimal("0"))
        rules = ["R2", "R5"] + rules_extra
        if facts.get("request") == "store_credit":
            return Decision("credit", rules, "solved",
                            _reply(policy, f"We have issued ${amt} in store credit for your {names} ({_cite(rules)})."),
                            f"{_cite(rules)}: day {day}, late return, store credit ${amt} as asked.",
                            amount=amt, moves=mv, needs_approval=amt > limit, label={"free": False}, day=day)
        if facts.get("request") == "exchange":
            return Decision("exchange", ["R2"], "solved",
                            _reply(policy, f"We're arranging an exchange for your {names} (R2)."),
                            f"R2: day {day}, late return, exchange requested.", label={"free": False}, day=day)
        bonus_txt = f", which includes a {bonus.normalize()}% bonus" if bonus else ""
        return Decision("offer_credit_or_exchange", rules, "waiting_on_customer",
                        _reply(policy, f"Your {names} was delivered {day} days ago. Refunds to the original payment "
                                       f"are for returns within {window} days, so we can't refund it, but we can "
                                       f"offer ${amt} in store credit{bonus_txt}, or an exchange ({_cite(rules)}). "
                                       f"Please reply and tell us which you would like."),
                        f"{_cite(rules)}: day {day}, offered store credit ${amt} or an exchange. No money moved.",
                        amount=amt, day=day)

    return Decision("decline", ["R2"], "solved",
                    _reply(policy, f"Thanks for getting in touch. Your {names} was delivered {day} days ago, past "
                                   f"our 60-day return limit, so we can't accept a return (R2). If it is faulty, "
                                   f"reply and tell us what went wrong."),
                    f"R2: day {day}, past 60 days, not defective. Declined.", day=day)
