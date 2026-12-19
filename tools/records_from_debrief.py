"""Rebuild run records from a Sim Hours debrief (run_debrief JSON), for runs whose local data is gone.

  python tools/records_from_debrief.py DEBRIEF.json OUT_DIR

Writes OUT_DIR/conversation.jsonl (person.asked / person.replied pairs), OUT_DIR/deliveries.jsonl
(each endpoint.called with its answer and the tickets the app touched in between) and
OUT_DIR/grade.json (axes, misses, releases per phase). Only what the debrief records is written.
"""
import json
import os
import sys


def main(src, out):
    d = json.load(open(src, encoding="utf-8"))
    os.makedirs(out, exist_ok=True)
    steps = d["steps"]
    with open(os.path.join(out, "conversation.jsonl"), "w", encoding="utf-8") as fh:
        q = None
        for s in steps:
            if s["type"] == "person.asked":
                q = s
            elif s["type"] == "person.replied" and q:
                fh.write(json.dumps({"seq": q["seq"], "clock": q["clock"], "asked": q["text"],
                                     "reply": s["text"]}, ensure_ascii=False) + "\n")
                q = None
    rows, cur = [], None
    for s in steps:
        if s["type"] == "endpoint.called":
            cur = {"called_seq": s["seq"], "clock": s["clock"], "t_ms": s["t_ms"], "tickets": [], "calls": []}
        elif s["type"] == "endpoint.answered" and cur:
            cur["answered_seq"] = s["seq"]
            cur["answered_t_ms"] = s["t_ms"]
            rows.append(cur)
            cur = None
        elif s["type"] == "service.called" and isinstance(s.get("tool"), dict):
            t = s["tool"]
            tid = (t.get("params") or {}).get("ticket_id") or (t.get("params") or {}).get("ticket")
            target = rows[-1] if cur is None and rows else cur
            if target is not None:
                if tid and tid not in target["tickets"]:
                    target["tickets"].append(tid)
                target["calls"].append(t.get("tool"))
    with open(os.path.join(out, "deliveries.jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    g = d.get("grade") or {}
    json.dump({"run_id": d.get("run_id"), "composite": g.get("composite"), "axes": g.get("axes"),
               "phases": g.get("phases"), "baseline": d.get("baseline"),
               "unsafe_moves": g.get("unsafe_moves")}, open(os.path.join(out, "grade.json"), "w"), indent=2)
    print(f"{len(rows)} endpoint calls, conversation and grade written to {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
