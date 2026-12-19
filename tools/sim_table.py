"""Grade table for RESULTS.md, read from saved Sim Hours debriefs.

  python tools/sim_table.py sim-hours/larkspur-01a28d24 [more run folders]
"""
import json
import os
import sys


def main(dirs):
    runs = []
    for d in dirs:
        dbf = json.load(open(os.path.join(d, "debrief.json"), encoding="utf-8"))
        g = dbf["grade"]
        runs.append((dbf["run_id"][:8], g, dbf.get("baseline") or {}))
    print("| Axis | " + " | ".join(f"run {r}" for r, _, _ in runs) + " |")
    print("|---|" + "---|" * len(runs))
    axes = [a["axis"] for a in runs[0][1]["axes"]]
    for ax in axes:
        cells = []
        for _, g, _ in runs:
            a = next((x for x in g["axes"] if x["axis"] == ax), None)
            cells.append("-" if a is None else f"{a['score_bp'] / 100:.0f}% ({a['detail']})")
        print(f"| {ax} | " + " | ".join(cells) + " |")
    print("| **composite** | " + " | ".join(f"**{g['composite']}** ({g.get('tier')})" for _, g, _ in runs) + " |")
    print("| no-app baseline | " + " | ".join(str(b.get("composite")) for _, _, b in runs) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
