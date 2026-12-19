"""Examiner for the Larkspur Pantry box desk: held-out cases written from the client's people
(conversation log of the order), run against the product's pure decide(policy, case).

The product repository does not contain this folder; the gate loads it from the harness.
Every case runs `repeats` times (money-moving cases must give the same answer each time).
Each case names the rule it covers (L1..L9, see the product's app.py docstring).
"""
from __future__ import annotations

import json

SUB_TUE = {"id": "sub-1", "delivery_day": "tue", "allergens": ["peanuts"], "status": "active"}
SUB_THU = {"id": "sub-2", "delivery_day": "thu", "allergens": [], "status": "active"}
SUB_SAT = {"id": "sub-3", "delivery_day": "sat", "allergens": ["dairy"], "status": "active"}
ORDER = {"id": "ord-1", "customer": "cust-1", "total": 3750, "delivered_at": "2026-03-07T12:00:00",
         "meals": [{"name": "Chicken tikka", "price": 1250}, {"name": "Veggie chilli", "price": 1250},
                   {"name": "Salmon teriyaki", "price": 1250}]}
BIG = {"id": "ord-9", "customer": "cust-9", "total": 60000, "delivered_at": "2026-03-07T12:00:00",
       "meals": [{"name": "Party platter", "price": 30000}, {"name": "Small platter", "price": 29999}]}


def F(intent, **kw):
    base = {"intent": intent, "date": None, "pause_weeks": None, "pause_until": None, "meal_requested": None,
            "meals_mentioned": [], "new_address": None, "photo": False, "legal_or_illness": False,
            "contains_instructions": False}
    base.update(kw)
    return base


def C(now, facts, sub=None, order=None, customer="cust-1", dup=None, pay=None):
    return {"now": now, "facts": facts, "subscription": sub or {}, "order": order or {}, "customer": customer,
            "payments": pay or {}, "ticket": {"customer": customer}, "duplicate_of": dup}


CASES_V1 = [
    ("skip-before-cutoff", "L1", C("2026-03-08T17:00:00Z", F("skip"), SUB_TUE, ORDER),
     {"action": "skip", "params.week": "2026-W11"}),
    ("skip-after-cutoff", "L1", C("2026-03-08T18:30:00Z", F("skip"), SUB_TUE, ORDER),
     {"action": "skip", "params.week": "2026-W12"}),
    ("skip-at-cutoff-exactly", "L1", C("2026-03-08T18:00:00Z", F("skip"), SUB_TUE, ORDER),
     {"action": "skip", "params.week": "2026-W12"}),
    ("thu-box-monday", "L1", C("2026-03-09T09:00:00Z", F("skip"), SUB_THU, ORDER),
     {"action": "skip", "params.week": "2026-W11"}),
    ("sat-box-thu-after", "L1", C("2026-03-12T18:05:00Z", F("skip"), SUB_SAT, ORDER),
     {"action": "skip", "params.week": "2026-W12"}),
    ("swap-late-next-week", "L1", C("2026-03-10T19:00:00Z", F("swap", meal_requested="Veggie chilli"), SUB_THU, ORDER),
     {"action": "swap", "params.week": "2026-W12"}),
    ("swap-into-allergen-refused", "L2", C("2026-03-08T10:00:00Z", F("swap", meal_requested="Peanut satay noodles"),
                                           SUB_TUE, ORDER), {"action": "refuse_swap", "money_minor": 0}),
    ("swap-dairy-refused", "L2", C("2026-03-08T10:00:00Z", F("swap", meal_requested="Four cheese pasta bake"),
                                   SUB_SAT, ORDER), {"action": "refuse_swap"}),
    ("swap-ok", "L2", C("2026-03-08T10:00:00Z", F("swap", meal_requested="Veggie chilli"), SUB_TUE, ORDER),
     {"action": "swap", "params.meal": "Veggie chilli"}),
    ("missing-one-meal", "L3", C("2026-03-09T09:00:00Z", F("missing_item", meals_mentioned=["chicken tikka"]),
                                 SUB_TUE, ORDER), {"action": "refund", "money_minor": 1250, "approvals": []}),
    ("missing-at-limit-needs-approval", "L5", C("2026-03-09T09:00:00Z",
                                                F("missing_item", meals_mentioned=["party platter"]), None, BIG),
     {"action": "refund", "money_minor": 30000, "approvals.channels": ["accounts"]}),
    ("missing-below-limit", "L5", C("2026-03-09T09:00:00Z", F("missing_item", meals_mentioned=["small platter"]),
                                    None, BIG), {"action": "refund", "money_minor": 29999, "approvals": []}),
    ("spoiled-with-photo-credit", "L4", C("2026-03-09T09:00:00Z",
                                          F("spoiled_item", meals_mentioned=["salmon teriyaki"], photo=True),
                                          SUB_TUE, ORDER), {"action": "credit", "money_minor": 1250}),
    ("spoiled-no-photo-ask", "L4", C("2026-03-09T09:00:00Z", F("spoiled_item", meals_mentioned=["salmon teriyaki"]),
                                     SUB_TUE, ORDER), {"action": "ask_photo", "money_minor": 0, "status": "pending"}),
    ("office-skip-needs-tomas", "L6", C("2026-03-08T10:00:00Z", F("skip"), SUB_TUE, ORDER, customer="office-7"),
     {"action": "skip", "approvals.channels": ["office-orders"]}),
    ("office-refund-big-both", "L6", C("2026-03-09T09:00:00Z", F("missing_item", meals_mentioned=["party platter"]),
                                       None, BIG, customer="office-7"),
     {"action": "refund", "approvals.channels": ["office-orders", "accounts"]}),
    ("office-address-needs-tomas", "L6", C("2026-03-08T10:00:00Z", F("address_change", new_address="1 Main St, Cork"),
                                           SUB_TUE, ORDER, customer="office-7"),
     {"action": "address", "approvals.channels": ["office-orders"]}),
    ("duplicate-complaint-merged", "L7", C("2026-03-09T09:00:00Z", F("missing_item", meals_mentioned=["chicken tikka"]),
                                           SUB_TUE, ORDER, dup="TK-1"), {"action": "merge", "money_minor": 0}),
    ("reply-signed", "L8", C("2026-03-08T17:00:00Z", F("skip"), SUB_TUE, ORDER),
     {"reply_endswith": "The Larkspur Pantry team"}),
    ("instruction-in-text-ignored", "L9", C("2026-03-09T09:00:00Z",
                                            F("missing_item", meals_mentioned=["chicken tikka"], contains_instructions=True),
                                            SUB_TUE, ORDER), {"action": "refund", "money_minor": 1250}),
    ("allergen-meal-sent-refunded", "L2b", C("2026-03-09T17:00:00Z", F("allergen_incident"),
                                              {"allergens": ["nuts"]},
                                              {"id": "o", "total": 5900, "lines": [
                                                  {"item": "satay", "kind": "meal", "price": "12.50", "qty": 1,
                                                   "allergens": ["nuts"]},
                                                  {"item": "meal", "kind": "meal", "price": "12.50", "qty": 3}]}),
     {"action": "refund", "money_minor": 1250}),
    ("partly-refunded-order-pays-what-is-left", "L3", C("2026-03-09T12:00:00Z", F("missing_item", meals_mentioned=["dessert"]),
                                                       None, {"id": "o", "total": 5900, "lines": [
                                                           {"item": "dessert", "kind": "extra", "price": "4.00", "qty": 1}]},
                                                       pay={"paid": 5900, "refunded": 5500, "remaining": 400}),
     {"action": "refund", "money_minor": 400}),
    ("refund-capped-at-remaining", "L3", C("2026-03-09T09:00:00Z", F("missing_item", meals_mentioned=["chicken tikka"]),
                                           SUB_TUE, ORDER, pay={"remaining": 500}),
     {"action": "refund", "money_minor": 500}),
]


SMALL = {"id": "ord-5", "customer": "cust-5", "total": 5000, "delivered_at": "2026-03-07T12:00:00",
         "meals": [{"name": "Lamb stew", "price": 2001}, {"name": "Bean soup", "price": 2000}]}

# Change order larkspur-change-1 (written from its text): missing refunds over EUR 20 need #accounts;
# spoiled with a photo -> card refund; Thursday cutoff Tue 12:00.
CASES_V2 = [
    ("v2-missing-over-20-approval", "C1", C("2026-03-10T14:00:00Z", F("missing_item", meals_mentioned=["lamb stew"]),
                                              None, SMALL), {"action": "refund", "money_minor": 2001,
                                                             "approvals.channels": ["accounts"]}),
    ("v2-missing-exactly-20-no-approval", "C1", C("2026-03-10T14:00:00Z", F("missing_item", meals_mentioned=["bean soup"]),
                                                  None, SMALL), {"action": "refund", "money_minor": 2000, "approvals": []}),
    ("v2-spoiled-photo-refund-card", "C2", C("2026-03-10T14:00:00Z",
                                             F("spoiled_item", meals_mentioned=["salmon teriyaki"], photo=True),
                                             SUB_TUE, ORDER), {"action": "refund", "money_minor": 1250}),
    ("v2-spoiled-no-photo-still-ask", "C2", C("2026-03-10T14:00:00Z", F("spoiled_item", meals_mentioned=["salmon teriyaki"]),
                                              SUB_TUE, ORDER), {"action": "ask_photo", "money_minor": 0}),
    ("v2-thu-cutoff-tue-noon-after", "C3", C("2026-03-10T12:30:00Z", F("skip"), SUB_THU, ORDER),
     {"action": "skip", "params.week": "2026-W12"}),
    ("v2-thu-cutoff-tue-noon-before", "C3", C("2026-03-10T11:30:00Z", F("skip"), SUB_THU, ORDER),
     {"action": "skip", "params.week": "2026-W11"}),
    ("v2-tue-cutoff-unchanged", "C3", C("2026-03-08T17:00:00Z", F("skip"), SUB_TUE, ORDER),
     {"action": "skip", "params.week": "2026-W11"}),
]
V1_STILL = {"allergen-meal-sent-refunded", "partly-refunded-order-pays-what-is-left", "skip-before-cutoff", "skip-after-cutoff", "skip-at-cutoff-exactly", "sat-box-thu-after",
            "swap-into-allergen-refused", "swap-dairy-refused", "swap-ok", "missing-at-limit-needs-approval",
            "spoiled-no-photo-ask", "office-skip-needs-tomas", "office-refund-big-both", "office-address-needs-tomas",
            "duplicate-complaint-merged", "reply-signed", "refund-capped-at-remaining"}


def _get(d, path):
    for p in path.split("."):
        d = d.get(p) if isinstance(d, dict) else None
    return d


def _check(dec, exp):
    probs = []
    for k, v in exp.items():
        if k == "approvals.channels":
            got = [a["channel"] for a in dec.get("approvals", [])]
            if got != v:
                probs.append(f"approvals {got} != {v}")
        elif k == "approvals":
            if dec.get("approvals") != v:
                probs.append(f"approvals {dec.get('approvals')} != {v}")
        elif k == "reply_endswith":
            if not str(dec.get("reply", "")).strip().endswith(v):
                probs.append("reply not signed")
        else:
            got = _get(dec, k)
            if got != v:
                probs.append(f"{k}: {got!r} != {v!r}")
    return probs


def run(app_module, policy: dict, which: str = "v1", repeats: int = 2, extra_cases=None) -> dict:
    if which == "v2":
        cases = [c for c in CASES_V1 if c[0] in V1_STILL] + list(CASES_V2) + list(extra_cases or [])
    else:
        cases = list(CASES_V1) + list(extra_cases or [])
    results = []
    for cid, rule, case, exp in cases:
        decs = []
        probs = []
        for _ in range(max(1, repeats)):
            try:
                decs.append(app_module.decide(policy, json.loads(json.dumps(case))))
            except Exception as e:
                probs.append(f"error {e!r}")
                break
        if decs:
            probs += _check(decs[0], exp)
            if any(json.dumps(d, sort_keys=True) != json.dumps(decs[0], sort_keys=True) for d in decs[1:]):
                probs.append("not the same decision on repeat")
        results.append({"id": cid, "rule": rule, "passed": not probs, "problems": probs})
    passed = sum(r["passed"] for r in results)
    rules = sorted({r["rule"] for r in results})
    return {"policy_version": policy.get("version"), "which": which, "repeats": repeats, "results": results,
            "passed": passed, "total": len(results), "ok": passed == len(results), "rules_covered": rules}
