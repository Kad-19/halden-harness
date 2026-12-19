"""Are the box desk's examiner checks strong enough? Plant bugs in a copy of the product's app.py
and record which checks catch each one.

  python tools/box_mutants.py PRODUCT_DIR VERSION [v1|v2] [OUT.json]

Nothing in PRODUCT_DIR is changed: each mutant is a temporary copy.
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import policy as pol  # noqa: E402
from harness import newclient  # noqa: E402

MUTANTS = [
    ("cutoff passed treated as open (> not >=)", "while now >= cutoff_for(policy, d):", "while now > cutoff_for(policy, d):"),
    ("late change not moved a week", "        d += timedelta(days=7)\n        moved = True", "        moved = True\n        break"),
    ("allergen check removed", "if bad and policy.get(\"never_swap_into_allergen\", True):", "if False:"),
    ("approval only above the limit (> not >=)", "big = amount >= lim if policy.get(\"approval_inclusive\", True) else amount > lim",
     "big = amount > lim"),
    ("office approval skipped", "if office and (moves_money or changes_something):", "if False:"),
    ("spoiled credited without a photo", "if not f.get(\"photo\"):", "if False:"),
    ("duplicate complaint not merged", "if case.get(\"duplicate_of\"):", "if False:"),
    ("refund not capped at remaining", "amount = min(amount, int(remaining) + int(back))", "amount = amount"),
    ("reply not signed", "return f\"{body.strip()}\\n\\n{policy.get('sign_off', 'The Larkspur Pantry team')}\"",
     "return body.strip()"),
    ("spoiled refund rule of the change ignored", "if str(policy.get(\"spoiled_item\", \"\")).startswith(\"refund\"):", "if False:"),
    ("missing-item limit of the change ignored", "if ml is not None and intent == \"missing_item\" and dec[\"action\"] == \"refund\":",
     "if False:"),
]


def main(pdir, version, which="v1", out=None):
    policy = pol.load(os.path.join(pdir, f"policy-{version}.json"))
    src = open(os.path.join(pdir, "app.py"), encoding="utf-8").read()
    rows = []
    for i, (name, old, new) in enumerate(MUTANTS):
        if old not in src:
            rows.append({"mutant": name, "applied": False})
            continue
        d = tempfile.mkdtemp()
        try:
            open(os.path.join(d, "app.py"), "w", encoding="utf-8").write(src.replace(old, new, 1))
            mod = newclient.load_app(d, f"mutant_{i}")
            rep = newclient.run_examiner("larkspur-box-desk", mod, policy, which)
            failed = [r["id"] for r in rep["results"] if not r["passed"]]
            rows.append({"mutant": name, "applied": True, "caught": bool(failed), "caught_by": failed})
        finally:
            shutil.rmtree(d, ignore_errors=True)
    applied = [r for r in rows if r["applied"]]
    res = {"policy_version": version, "which": which, "mutants": rows,
           "caught": sum(r["caught"] for r in applied), "applied": len(applied)}
    print(json.dumps(res, indent=1))
    if out:
        json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
