"""Are the examiner checks strong enough? Plant bugs in the engine and see which checks catch them.

Run: python -m tests.mutants      (copies the repo to a temp folder per mutant; nothing here is changed)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MUTANTS = [
    ("approval at or above the limit (>=)", "needs_approval=amt > limit", "needs_approval=amt >= limit"),
    ("day 30 treated as late (<)", "if day <= window:", "if day < window:"),
    ("label fee not deducted", "mv = moves_less_fee(label_fee)\n        amt = sum", "mv = moves_less_fee(Decimal('0'))\n        amt = sum"),
    ("final sale ignored", "if any(ln.get(\"final_sale\") for ln in lines):", "if False:"),
    ("R11 return count off by one (>=)", "if n90 is not None and n90 > int(", "if n90 is not None and n90 >= int("),
    ("kit share ignored", "if back and len(back) < len(parts):", "if False:"),
    ("R6 cap removed", "if v > cap:", "if False:"),
    ("gift gets refund not credit", "if order.get(\"gift\"):", "if False:"),
    ("late credit bonus ignored", "m.amount = money(m.amount * (Decimal(100) + bonus) / Decimal(100))\n        amt",
     "m.amount = m.amount\n        amt"),
]


def main() -> int:
    caught = 0
    for name, old, new in MUTANTS:
        tmp = tempfile.mkdtemp(prefix="mutant-")
        shutil.copytree(os.path.join(ROOT, "app"), os.path.join(tmp, "app"))
        shutil.copytree(os.path.join(ROOT, "checks"), os.path.join(tmp, "checks"))
        path = os.path.join(tmp, "app", "engine.py")
        src = open(path, encoding="utf-8").read()
        if old not in src:
            print(f"SKIP  {name} (pattern not found)")
            continue
        open(path, "w", encoding="utf-8").write(src.replace(old, new))  # every occurrence
        r = subprocess.run([sys.executable, "-m", "checks.run_checks"], cwd=tmp, capture_output=True, text=True)
        killed = r.returncode != 0
        caught += killed
        fails = [ln.split()[1] for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
        print(f"{'CAUGHT' if killed else 'MISSED'}  {name}  {fails}")
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{caught}/{len(MUTANTS)} planted bugs caught by the examiner checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
