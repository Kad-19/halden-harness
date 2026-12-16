"""The release gate: a version ships only when the examiner's checks pass on it."""
from __future__ import annotations

import json

from app import policy as pol
from checks import run_checks

INVARIANT_IDS = {"E5", "E6", "E8", "E10"}  # outcomes no number change should alter


def gate_v1(policy: dict) -> dict:
    return run_checks.run(policy, "v1")


def gate_change(old: dict, new: dict, parsed: dict) -> dict:
    """Checks for a changed policy.

    * the change text must parse completely (no sentence the harness could not map),
    * hand-off, identification and final-sale cases keep their outcomes,
    * if the change is the one the examiner has cases for, those cases must pass too.
    """
    report = {"policy_version": new["version"], "parsed": parsed, "results": []}
    if parsed["unparsed"]:
        report["results"].append({"id": "parse", "passed": False, "problems": parsed["unparsed"]})
    inv = run_checks.run(dict(new, previous_version=None), "v1")
    report["results"] += [r for r in inv["results"] if r["id"] in INVARIANT_IDS]
    ref_text = run_checks.load_cases()["v2_change_text"]
    ref = pol.parse_change(ref_text)["changes"]
    if json.dumps(ref, sort_keys=True) == json.dumps(parsed["changes"], sort_keys=True):
        report["results"] += run_checks.run(new, "v2")["results"]
        report["examiner_cases_for_this_change"] = True
    else:
        report["examiner_cases_for_this_change"] = False
    report["passed"] = sum(r["passed"] for r in report["results"])
    report["total"] = len(report["results"])
    report["ok"] = report["passed"] == report["total"]
    return report
