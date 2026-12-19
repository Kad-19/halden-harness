"""Export one run's harness records into the repository's record folders.

  python tools/export_records.py RUN_LABEL [DATA_DIR]

Reads DATA_DIR/harness.sqlite (default data/) and writes, for every product in it:
  ledger/<RUN_LABEL>/<product>.jsonl        every stage run (stage, harness, model, tokens, seconds, outcome)
  deliveries/<RUN_LABEL>.jsonl              every delivery: request id, version that served it, status, times
  conversations/<RUN_LABEL>/<product>.jsonl the question-and-answer log that produced the mold
  releases/<RUN_LABEL>.json                 each release: version, commit, time, run
Nothing is computed that the records do not hold.
"""
import json
import os
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(label, data=None):
    data = data or os.path.join(ROOT, "data")
    db = sqlite3.connect(os.path.join(data, "harness.sqlite"))
    kv = {}
    for ns, k, v in db.execute("SELECT ns, k, v FROM kv"):
        kv.setdefault(ns, {})[k] = json.loads(v)
    for d in ("ledger", "deliveries", "conversations", "releases"):
        os.makedirs(os.path.join(ROOT, d), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "ledger", label), exist_ok=True)
    cols = ["id", "product", "stage", "harness", "model", "tokens_in", "tokens_out", "cost_usd", "started",
            "ended", "outcome", "commit_sha", "detail"]
    by_prod = {}
    for row in db.execute(f"SELECT {','.join(cols)} FROM ledger ORDER BY id"):
        r = dict(zip(cols, row))
        r["seconds"] = round(r["ended"] - r["started"], 3)
        r["detail"] = json.loads(r["detail"] or "{}")
        by_prod.setdefault(r["product"], []).append(r)
    for p, rows in by_prod.items():
        with open(os.path.join(ROOT, "ledger", label, f"{p}.jsonl"), "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    dcols = ["request_id", "product", "kind", "version", "status", "summary", "virtual_now", "received", "answered"]
    with open(os.path.join(ROOT, "deliveries", f"{label}.jsonl"), "w", encoding="utf-8") as fh:
        for row in db.execute(f"SELECT {','.join(dcols)} FROM deliveries ORDER BY received"):
            r = dict(zip(dcols, row))
            r["seconds"] = round((r["answered"] or 0) - (r["received"] or 0), 3)
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.makedirs(os.path.join(ROOT, "conversations", label), exist_ok=True)
    for pid in kv.get("product", {}):
        src = os.path.join(data, "products", pid, "discovery", "conversation.jsonl")
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(ROOT, "conversations", label, f"{pid}.jsonl"))
    rel = sorted(kv.get("release", {}).values(), key=lambda r: r.get("at", 0))
    json.dump(rel, open(os.path.join(ROOT, "releases", f"{label}.json"), "w"), indent=1)
    print(f"ledger rows {sum(len(v) for v in by_prod.values())}, releases {len(rel)}, written under {ROOT}")


if __name__ == "__main__":
    main(*sys.argv[1:])
