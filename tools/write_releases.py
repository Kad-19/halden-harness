"""Build RELEASES.md from releases/<label>.json (written by export_records.py) and check that every
commit is in the product repository.

  python tools/write_releases.py PRODUCT_REPO_DIR label:run_id [label:run_id ...]
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(repo, *labels):
    out = ["# Releases", "",
           "Every release the harness made in a submitted or graded Sim Hours run, from its records "
           "(`releases/<run>.json`, written by `tools/export_records.py`). Each commit is in the "
           "box desk repository (`git -C <repo> cat-file -e <sha>` checked when this file was written).", ""]
    for item in labels:
        label, run_id = item.split(":", 1)
        rel = json.load(open(os.path.join(ROOT, "releases", f"{label}.json")))
        out += [f"## {label} (Sim Hours run `{run_id}`)", "",
                "| Version | Commit | Released (UTC) | How | Order | In repo |", "|---|---|---|---|---|---|"]
        for r in rel:
            sha = r.get("commit") or ""
            ok = subprocess.run(["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"],
                                capture_output=True).returncode == 0 if sha else False
            how = "change order" if r.get("order_id", "").startswith("larkspur-change") else \
                ("fix during shift" if r.get("hotfix") else "build")
            at = datetime.fromtimestamp(r["at"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            out.append(f"| {r['version']} | `{sha[:12]}` | {at} | {how} | {r.get('order_id', '-')} | "
                       f"{'yes' if ok else 'NO'} |")
        out.append("")
    open(os.path.join(ROOT, "RELEASES.md"), "w").write("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main(*sys.argv[1:])
