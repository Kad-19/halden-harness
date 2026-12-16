"""Policy versions for the returns desk.

A policy version is plain data (a dict) that the engine reads. Version 1 comes from the
mold built in discovery; a change order produces the next version with `apply_change`.
Nothing here moves money or calls a service.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import date

# Version 1 as written in the brief and the client's policy page (R1-R12).
# Every value is a default until discovery confirms it; the mold records which ones were confirmed.
POLICY_V1: dict = {
    "version": "1.0.0",
    "name": "Returns policy v1",
    "refund_window_days": 30,          # R1: day 0 = delivery day, day 30 inside
    "holiday_window": None,            # set by a change order: {"from","to","days"}
    "late_window_days": 60,            # R2: day 31..60 store credit or exchange
    "late_credit_bonus_pct": 0,        # change order: bonus on late-return credit
    "defect_cover_days": 365,          # R3
    "label_fee": "8.00",               # R5
    "incomplete_deduction_pct": 15,    # R7
    "approval_limit": "250.00",        # R10: strictly above needs approval
    "approval_channel": "#refund-approvals",
    "handoff_max_returns_90d": 3,      # R11: more than 3 returns in 90 days
    "sign_off": "Halden Trail Support",
    "create_return_labels": True,
    "notify_refund_channels": [],      # change orders may ask to post refunds in a channel
}


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save(policy: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(policy, fh, indent=2, sort_keys=True)
        fh.write("\n")


def bump(version: str) -> str:
    major, minor, _patch = (int(x) for x in version.split("."))
    return f"{major}.{minor + 1}.0"


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"])}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})


def _parse_month_day(text: str):
    m = re.match(r"\s*([A-Za-z]+)\.?\s+(\d{1,2})", text)
    if m and m.group(1).lower() in _MONTHS:
        return _MONTHS[m.group(1).lower()], int(m.group(2))
    m = re.match(r"\s*(\d{1,2})\s+([A-Za-z]+)", text)
    if m and m.group(2).lower() in _MONTHS:
        return _MONTHS[m.group(2).lower()], int(m.group(1))
    return None


def parse_change(text: str) -> dict:
    """Read a change order into a list of field changes, deterministically.

    Returns {"changes": {field: value}, "unparsed": [sentences we could not map]}.
    The harness refuses to ship a change that has unparsed sentences without a person,
    except sentences that only say nothing else changes.
    """
    changes: dict = {}
    unparsed: list[str] = []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    for s in sentences:
        low = s.lower()
        hit = False
        # Holiday window: "Orders delivered from November 15 to December 31 get 45 days for a full refund"
        m = re.search(r"delivered (?:from|between) (.+?) (?:to|and|through|until) (.+?) get (\d+) days", low)
        if m:
            a, b = _parse_month_day(m.group(1)), _parse_month_day(m.group(2))
            if a and b:
                changes["holiday_window"] = {"from": list(a), "to": list(b), "days": int(m.group(3))}
                hit = True
        m = re.search(r"other orders keep (\d+)", low)
        if m:
            changes["refund_window_days"] = int(m.group(1))
            hit = True
        m = re.search(r"(\d+(?:\.\d+)?)\s*% bonus", low)
        if m and "credit" in low:
            changes["late_credit_bonus_pct"] = float(m.group(1))
            if "after the label fee" not in low and "after the fee" not in low:
                unparsed.append(s + "  [bonus order vs label fee not stated]")
            hit = True
        m = re.search(r"approval limit (?:drops|goes|changes|moves|rises|is)\s*(?:down|up)?\s*(?:to)?\s*\$?(\d+(?:\.\d{1,2})?)", low)
        if m:
            changes["approval_limit"] = f"{float(m.group(1)):.2f}"
            hit = True
        m = re.search(r"label fee (?:is|becomes|goes to|rises to|drops to)\s*\$?(\d+(?:\.\d{1,2})?)", low)
        if m:
            changes["label_fee"] = f"{float(m.group(1)):.2f}"
            hit = True
        m = re.search(r"post (?:every|each|all) refunds? (?:in|to) (#[\w-]+)", low)
        if m:
            chans = list(changes.get("notify_refund_channels") or [])
            chans.append(m.group(1))
            changes["notify_refund_channels"] = chans
            hit = True
        if not hit:
            if re.search(r"everything else (stays|remains)|nothing else changes|starts now|takes effect", low):
                hit = True  # framing sentence, no rule change
        if not hit:
            unparsed.append(s)
    return {"changes": changes, "unparsed": unparsed}


def apply_change(policy: dict, parsed: dict, change_text: str) -> dict:
    new = copy.deepcopy(policy)
    new.update(parsed["changes"])
    new["version"] = bump(policy["version"])
    new["name"] = f"Returns policy {new['version']}"
    new["change_text"] = change_text
    new["previous_version"] = policy["version"]
    return new


def window_for(policy: dict, delivered: date) -> int:
    hw = policy.get("holiday_window")
    if hw:
        fm, fd = hw["from"]
        tm, td = hw["to"]
        start = date(delivered.year, fm, fd)
        end = date(delivered.year, tm, td)
        if start <= delivered <= end:
            return int(hw["days"])
    return int(policy["refund_window_days"])
