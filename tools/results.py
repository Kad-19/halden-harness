"""Figures for RESULTS.md, computed only from the exported records.

  python tools/results.py LABEL

Reads ledger/LABEL/*.jsonl and deliveries/LABEL.jsonl and prints markdown tables:
per stage (runs, seconds, model tokens, cost), per delivery (count, latency), per accepted change
(order received -> report_change_live), and model routing at serve time (which reader decided).
Cost is 0.00 USD for every row: every model call used a free tier, and the builder's tokens are not
metered by the harness (CLAIMS.md).
"""
import glob
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def main(label):
    rows = []
    for f in glob.glob(os.path.join(ROOT, "ledger", label, "*.jsonl")):
        rows += load(f)
    by = {}
    for r in rows:
        b = by.setdefault(r["stage"], {"n": 0, "s": 0.0, "ti": 0, "to": 0, "cost": 0.0, "outcomes": {}})
        b["n"] += 1
        b["s"] += r["seconds"]
        b["ti"] += r.get("tokens_in") or 0
        b["to"] += r.get("tokens_out") or 0
        b["cost"] += r.get("cost_usd") or 0.0
        b["outcomes"][r["outcome"]] = b["outcomes"].get(r["outcome"], 0) + 1
    print(f"### Per stage ({label})\n")
    print("| Stage | Runs | Seconds (sum) | Tokens in | Tokens out | Cost USD | Outcomes |")
    print("|---|---|---|---|---|---|---|")
    for st in sorted(by, key=lambda k: min(r["started"] for r in rows if r["stage"] == k)):
        b = by[st]
        print(f"| {st} | {b['n']} | {b['s']:.1f} | {b['ti']} | {b['to']} | {b['cost']:.2f} | "
              f"{', '.join(f'{k} {v}' for k, v in sorted(b['outcomes'].items()))} |")
    tot_s = sum(b["s"] for b in by.values())
    print(f"\nLedger rows {len(rows)}; seconds summed over rows {tot_s:.1f}; cost {sum(b['cost'] for b in by.values()):.2f} USD.\n")

    dpath = os.path.join(ROOT, "deliveries", f"{label}.jsonl")
    if os.path.exists(dpath):
        d = load(dpath)
        lat = [x["seconds"] for x in d if x.get("seconds") is not None]
        tickets = [x for x in d if x["kind"] == "ticket.created"]
        reads = [r for r in rows if r["stage"] == "serve.read"]
        print(f"### Per delivery ({label})\n")
        print(f"Deliveries recorded: {len(d)} ({len(tickets)} tickets). Seconds from receipt to the recorded "
              f"answer: median {statistics.median(lat):.1f}, p90 {sorted(lat)[int(0.9 * (len(lat) - 1))]:.1f}, "
              f"max {max(lat):.1f}.")
        st = {}
        for x in d:
            st[x["status"]] = st.get(x["status"], 0) + 1
        print("Statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(st.items())) + ".")
        ver = {}
        for x in d:
            ver[x["version"]] = ver.get(x["version"], 0) + 1
        print("Served by version: " + ", ".join(f"{k} {v}" for k, v in sorted(ver.items(), key=lambda kv: str(kv[0]))) + ".")
        rd = {}
        tok_i = tok_o = 0
        for r in reads:
            key = f"{r['outcome']}:{(r.get('detail') or {}).get('provider') or '-'}"
            rd[key] = rd.get(key, 0) + 1
            tok_i += r.get("tokens_in") or 0
            tok_o += r.get("tokens_out") or 0
        print(f"Reader per ticket (outcome:provider): " + ", ".join(f"{k} {v}" for k, v in sorted(rd.items())) +
              f". Model tokens at serve time: {tok_i} in, {tok_o} out, over {len(reads)} reads "
              f"({(tok_i + tok_o) / max(1, len(reads)):.0f} per read).\n")

    ch = [r for r in rows if r["stage"].startswith("build.change") or r["stage"] in
          ("release.report_change_live", "deploy.switch")]
    if ch:
        print(f"### Per accepted change ({label})\n")
        for r in sorted(ch, key=lambda r: r["started"]):
            print(f"- {r['stage']}: {r['seconds']:.1f} s, {r['outcome']}")
        print()


if __name__ == "__main__":
    main(sys.argv[1])
