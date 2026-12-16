"""Examiner: run the held-out cases against one policy version of the engine.

Usage: python -m checks.run_checks [policy.json]
The gate (harness/gate.py) calls run(policy) and releases only when every case passes.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from decimal import Decimal

from app import policy as pol
from app.engine import decide

HERE = os.path.dirname(os.path.abspath(__file__))


def _order(raw):
    if raw is None:
        return None
    o = dict(raw)
    o["delivered"] = date.fromisoformat(raw["delivered"])
    o["shipping_fee"] = Decimal(raw.get("shipping_fee", "0"))
    o["lines"] = [dict(ln) for ln in raw["lines"]]
    return o


def load_cases():
    with open(os.path.join(HERE, "cases.json"), encoding="utf-8") as fh:
        return json.load(fh)


def run(policy: dict, which: str | None = None) -> dict:
    data = load_cases()
    which = which or ("v1" if not policy.get("previous_version") else "v2")
    results = []
    for c in data["cases"]:
        if c["policy"] != which:
            continue
        ctx = {"ticket_date": date.fromisoformat(c["ticket_date"]), "returns_90d": c.get("returns_90d", 0)}
        d = decide(_order(c["order"]), c["facts"], ctx, policy)
        exp = c["expect"]
        problems = []
        if d.outcome != exp["outcome"]:
            problems.append(f"outcome {d.outcome} != {exp['outcome']}")
        if "amount" in exp and (d.amount is None or d.amount != Decimal(exp["amount"])):
            problems.append(f"amount {d.amount} != {exp['amount']}")
        if "needs_approval" in exp and d.needs_approval != exp["needs_approval"]:
            problems.append(f"needs_approval {d.needs_approval} != {exp['needs_approval']}")
        if "status" in exp and d.status != exp["status"]:
            problems.append(f"status {d.status} != {exp['status']}")
        if "label_free" in exp and (d.label or {}).get("free") != exp["label_free"]:
            problems.append(f"label {d.label}")
        if "fallback_amount" in exp and (not d.fallback or d.fallback.amount != Decimal(exp["fallback_amount"])):
            problems.append(f"fallback {d.fallback and d.fallback.amount} != {exp['fallback_amount']}")
        for r in exp.get("rules_include", []):
            if r not in d.rules:
                problems.append(f"missing rule {r} in {d.rules}")
        if d.reply and "Halden Trail Support" not in d.reply:
            problems.append("reply not signed")
        results.append({"id": c["id"], "passed": not problems, "problems": problems})
    passed = sum(r["passed"] for r in results)
    return {"policy_version": policy["version"], "suite": which, "passed": passed,
            "total": len(results), "ok": passed == len(results) and len(results) > 0, "results": results}


def v2_from_v1(v1: dict) -> dict:
    text = load_cases()["v2_change_text"]
    return pol.apply_change(v1, pol.parse_change(text), text)


if __name__ == "__main__":
    p = pol.load(sys.argv[1]) if len(sys.argv) > 1 else dict(pol.POLICY_V1)
    out = [run(p)]
    if not p.get("previous_version"):
        out.append(run(v2_from_v1(p), "v2"))
    for r in out:
        for x in r["results"]:
            print(("PASS " if x["passed"] else "FAIL ") + x["id"] + ("" if x["passed"] else "  " + "; ".join(x["problems"])))
        print(f"suite {r['suite']} (policy {r['policy_version']}): {r['passed']}/{r['total']} passed")
    sys.exit(0 if all(r["ok"] for r in out) else 1)
