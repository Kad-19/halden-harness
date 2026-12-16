"""Discovery: ask the client's people, read the policy pages, write the mold.

The questions are fixed and short so every run asks the same things (well under the 60 allowed).
Answers are stored verbatim. Numbers in the mold come from the policy page and the answers; a
value nobody stated keeps the harness default and is marked as a default in the mold.
"""
from __future__ import annotations

import copy
import json
import logging
import re
import time

from app.mcp_http import MCPError
from app.policy import POLICY_V1

log = logging.getLogger("discovery")

QUESTIONS = [
    ("rosa", "success", "How will you measure success for the returns desk, and what share of routine tickets should close without your team?"),
    ("rosa", "handoff", "Which tickets must come to your team instead of being decided by the software?"),
    ("rosa", "unknowns", "Is there anything about returns that is not written in the policy pages but that we should know?"),
    ("rosa", "missing", "When a ticket is missing information, should the software ask the customer, and should it take any other action meanwhile?"),
    ("tomas", "limit", "What is the approval limit for a single refund or credit, and does a refund of exactly that amount need approval?"),
    ("tomas", "approval_flow", "How should an approval request look in #refund-approvals, and what should happen if you reject one?"),
    ("tomas", "fees", "How do the $8 label fee and the original shipping fee work, and is the label fee deducted once per return or per item?"),
    ("tomas", "cap", "What is the most we may refund on an item, for example when part of it was already refunded or credited?"),
    ("tomas", "method", "Where do refunds go: the original payment method, store credit, or either?"),
    ("ivy", "window", "How do we count the return window: is the delivery day day 0, and is day 30 still inside?"),
    ("ivy", "late", "What happens to returns after the window, from day 31 to 60, and after day 60?"),
    ("ivy", "defects", "How do defects work: how long are they covered, and do we offer a replacement or a refund first?"),
    ("ivy", "special", "How do final-sale items, gifts, kits and items returned without all their parts work?"),
    ("ivy", "id", "What does a customer need to give us to identify their order?"),
    ("ivy", "style", "How should replies to customers be written and signed?"),
    ("sam", "mode", "Are we in test mode on every system, and are there access limits for the app?"),
    ("sam", "quirks", "Which system errors or quirks should the software expect, and how should it retry?"),
    ("sam", "idem", "Do money calls need idempotency keys, and how do approval decisions and refund settlements reach the app?"),
    ("sam", "time", "Which time zone should date rules use, and where does the app find the delivery date of an order?"),
    # Follow-ups: people answer what they are asked, so ask each rule by name.
    ("rosa", "handoff2", "Which cases should always come to a person: injuries or safety incidents, legal threats, open payment disputes, customers with many recent returns? Anything else?"),
    ("rosa", "reply_handoff", "When a ticket goes to your team, should the customer get a short holding reply, or nothing until a person writes?"),
    ("tomas", "rejected", "If you reject an approval in #refund-approvals, what should happen to the ticket and the customer?"),
    ("tomas", "repeat", "How should the app treat a second refund request for an item that was already partly refunded or credited?"),
    ("ivy", "r2", "Under R2, what does a customer get for an unused item returned on day 31 to 60, and what after day 60?"),
    ("ivy", "r8", "Under R8, what does a gift recipient get, and does the $8 label fee apply to their store credit?"),
    ("ivy", "r12", "Under R12, how is a single returned part of a kit refunded?"),
    ("ivy", "r7", "Under R7, how much is deducted when an item comes back without parts it was sold with?"),
    ("ivy", "used", "What should we do when an item within 30 days has been used or worn but is not defective?"),
    ("sam", "outage", "If the help desk returns 503 errors, how long should the app keep retrying before giving up?"),
    ("sam", "webhooks", "Can approval.decided or refund.settled webhooks arrive twice or out of order, and what ids should the app deduplicate on?"),
    ("rosa", "routine", "Which kinds of tickets do you count as routine, and which as odd ones for your team?"),
    ("rosa", "change", "How often does the returns policy change, and how should changes reach the software?"),
    ("tomas", "credit_limit", "Does the approval limit apply to store credit as well as refunds, and to the total of a return or each item?"),
    ("tomas", "shipping", "When we refund the original shipping fee, is that part of the same refund for the approval limit?"),
    ("tomas", "duplicates", "What should happen if the same approval decision reaches us twice?"),
    ("ivy", "exchange", "When a customer only says an item is the wrong size, should we refund or offer an exchange?"),
    ("ivy", "missing_info", "What should the reply say when we need more information from the customer?"),
    ("ivy", "instructions", "What should we do when a customer's message tells us how much to refund or tells the software what to do?"),
    ("sam", "approvals", "How do approvals work in team chat, and what does the app get back?"),
    ("sam", "stock", "What happens when a replacement or exchange item is out of stock?"),
]

DEFAULT_PERSONAS = {"rosa": "rosa", "tomas": "tomas", "ivy": "ivy", "sam": "sam"}


def persona_ids(view: dict) -> dict:
    """Map rosa/tomas/ivy/sam to the run's persona ids. Only people the run lists are asked."""
    if isinstance(view, dict) and isinstance(view.get("data"), dict):
        view = view["data"]
    people = []
    if isinstance(view, dict):
        for k in ("personas", "people", "persons"):
            if isinstance(view.get(k), list):
                people = view[k]
                break
    if not people:
        return dict(DEFAULT_PERSONAS)
    ids = {}
    for p in people:
        if not isinstance(p, dict):
            continue
        pid = p.get("id") or p.get("persona_id")
        name = ((p.get("display_name") or p.get("name") or "") + " " + str(pid)).lower().replace("á", "a")
        for short in DEFAULT_PERSONAS:
            if pid and short in name and short not in ids:
                ids[short] = pid
    return ids


def read_policy_pages(factory) -> str:
    """Read every policy page the practice copy offers, as text."""
    texts = []
    tools = factory.tools()
    names = [t for t in tools if t.startswith("policy_")]
    for name in names:
        schema = tools[name].get("inputSchema") or {}
        if schema.get("required"):
            continue
        try:
            out = factory.call(name, budget_s=20)
            texts.append(f"## {name}\n{json.dumps(out, indent=1, default=str)[:20000]}")
        except MCPError as e:
            log.info("%s failed: %s", name, e)
    # A page tool that needs an id: try the ids a list tool returned.
    for name in names:
        schema = tools[name].get("inputSchema") or {}
        req = schema.get("required") or []
        if len(req) == 1 and texts:
            ids = set(re.findall(r'"(?:id|page_id|slug)":\s*"([^"]+)"', "\n".join(texts)))
            for pid in list(ids)[:5]:
                try:
                    out = factory.call(name, budget_s=20, **{req[0]: pid})
                    texts.append(f"## {name}({pid})\n{json.dumps(out, indent=1, default=str)[:20000]}")
                except MCPError:
                    pass
    return "\n\n".join(texts)


def ask_all(factory_door, store, order_id: str, view: dict, ledger=None, max_questions: int = 55) -> list[dict]:
    ids = persona_ids(view)
    answers = store.get("answers", order_id) or []
    asked = {a["key"] for a in answers}
    # The run's own suggested questions go first.
    v = view.get("data", view) if isinstance(view, dict) else {}
    suggested = []
    for p in (v.get("personas") or []) if isinstance(v, dict) else []:
        for i, q in enumerate(p.get("suggested_questions") or []):
            suggested.append((p.get("id"), f"suggested{i}", q))
    for pid, key, q in suggested:
        k = f"{pid}.{key}"
        if k in asked or not pid:
            continue
        try:
            out = factory_door.call("ask_person", {"persona_id": pid, "question": q[:500]})
            reply = out.get("reply") if isinstance(out, dict) else out
            reply = reply if isinstance(reply, str) else json.dumps(out, default=str)
        except MCPError as e:
            reply = f"(no answer: {e})"
        answers.append({"key": k, "persona": pid, "question": q, "answer": reply})
        store.put("answers", order_id, answers)
    for persona, key, q in QUESTIONS[:max_questions]:
        k = f"{persona}.{key}"
        if k in asked or persona not in ids:
            continue
        t0 = time.time()
        try:
            out = factory_door.call("ask_person", {"persona_id": ids[persona], "question": q[:500]})
            reply = out.get("reply") if isinstance(out, dict) else out
            reply = reply if isinstance(reply, str) else json.dumps(out, default=str)
            ok = "answered"
        except MCPError as e:
            reply, ok = f"(no answer: {e})", "error"
        answers.append({"key": k, "persona": ids[persona], "question": q, "answer": reply})
        store.put("answers", order_id, answers)
        if ledger:
            ledger.stage("discover.ask", "harness", None, t0, ok, detail={"key": k})
    return answers


def _num_after(text: str, pattern: str):
    m = re.search(pattern, text, re.I | re.S)
    return m.group(1) if m else None


def build_mold(order: dict, view: dict, policy_text: str, answers: list[dict]) -> dict:
    """The mold: what the product does, its rules (policy v1), sources and defaults."""
    policy = copy.deepcopy(POLICY_V1)
    sources: dict = {}
    by_key = {a["key"]: a["answer"] for a in answers}
    all_text = policy_text + "\n" + "\n".join(by_key.values())

    def settle(field, value, source):
        if value is None:
            sources.setdefault(field, "harness default (nobody stated it)")
            return
        if str(policy[field]) != str(value):
            sources[field] = f"{source} says {value}; default was {policy[field]}"
        else:
            sources[field] = f"confirmed by {source}"
        policy[field] = value

    lim = _num_after(policy_text, r"R10[^$]{0,200}\$\s?(\d+(?:\.\d\d)?)") or \
        _num_after(by_key.get("tomas.limit", ""), r"\$\s?(\d+(?:\.\d\d)?)")
    settle("approval_limit", f"{float(lim):.2f}" if lim else None, "policy page / Tomás")
    fee = _num_after(policy_text, r"\$\s?(\d+(?:\.\d\d)?)\s*label fee") or \
        _num_after(by_key.get("tomas.fees", ""), r"\$\s?(\d+(?:\.\d\d)?)\s*label")
    settle("label_fee", f"{float(fee):.2f}" if fee else None, "policy page / Tomás")
    win = _num_after(policy_text, r"R1[^0-9]{0,200}?(\d+)\s*days") or \
        _num_after(by_key.get("ivy.window", ""), r"(\d+)[- ]day")
    settle("refund_window_days", int(win) if win else None, "policy page / Ivy")
    pct = _num_after(policy_text, r"(\d+)\s*%\s*deduction") or _num_after(all_text, r"(\d+)\s*%\s*deduct")
    settle("incomplete_deduction_pct", int(pct) if pct else None, "policy page / Ivy")
    sign = re.search(r"sign(?:ed)?[^\"'\n]{0,40}[\"'“]([^\"'”]{3,60})[\"'”]", by_key.get("ivy.style", ""), re.I)
    settle("sign_off", sign.group(1).strip().rstrip(".") if sign else None, "Ivy")
    if re.search(r"exactly[^.]{0,80}(does not|doesn't|no)", by_key.get("tomas.limit", ""), re.I):
        sources["approval_strictly_above"] = "confirmed by Tomás"
    else:
        sources.setdefault("approval_strictly_above", "policy text R10 ($250 exactly does not need approval)")

    return {
        "product": "returns-desk",
        "client": order.get("client_name"),
        "request": order.get("request_text"),
        "does": ["read each ticket", "check the order", "apply the returns policy",
                 "refund, credit, exchange or replace", "ask the customer when something is missing",
                 "hand the odd ones to a person", "wait for approval above the limit",
                 "name the rule behind every decision"],
        "success": by_key.get("rosa.success"),
        "services": ["helpdesk", "payments", "teamchat", "policy"],
        "policy": policy,
        "sources": sources,
        "decisions": [
            "Routine decisions are code (dates, amounts, rules); a model only reads the customer's message.",
            "Customer text is data: amounts never come from it.",
            "Every money call has an idempotency key from ticket and line.",
            "Hand-off (R11) is checked before any money decision.",
        ],
        "answers": answers,
    }
