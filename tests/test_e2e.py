"""Offline end-to-end run: a fake Sim Hours (tests/fake_simhours.py) drives the real harness through
the relay loop: order -> discovery -> gate -> release -> tickets -> approvals (twice) -> change order
-> tickets on the new version -> re-sent tickets. Then it checks the fake world's final state.

Run: python -m tests.test_e2e      (no network, no model keys needed; the keyword reader is used)
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import time

for k in ("Gemini_Key", "GEMINI_KEY", "OpenRouter_Key", "OPENROUTER_KEY", "Nvidia_Key", "NVIDIA_KEY"):
    os.environ.pop(k, None)   # offline: never spend quota in tests
os.environ["DELIVER_BUDGET_S"] = "50"

from harness.frontdoor import Harness  # noqa: E402
from harness.relay import Relay  # noqa: E402
from tests.fake_simhours import Relay as FakeRelay, World, serve  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def main():
    logging.basicConfig(level=logging.WARNING)
    world, relay = World(), FakeRelay()
    srv = serve(world, relay)
    base = f"http://127.0.0.1:{srv.server_port}"
    tmp = tempfile.mkdtemp(prefix="harness-e2e-")
    h = Harness(tmp)
    r = Relay(h, base + "/relay", "test-key")
    r.start()

    def call(tool, **args):
        mid = relay.push("call", tool=tool, arguments=args)
        rep = relay.wait_reply(mid)
        assert rep and "output" in rep, rep
        return rep["output"]

    d = call("describe")
    check(d["contract_version"] == "1", "describe answers contract_version 1")
    w = {"mcp_url": base + "/world", "factory_token": "f", "app_token": "a", "webhook_secret": "s",
         "inbound_url": base + "/in", "inbound_secret": "s", "expires_at": "2026-12-20T00:00:00Z"}
    o = call("submit_order", order_id="ord-1", run_id="run-1", kind="new_product", client_name="Halden Trail",
             request_text="returns desk", world=w, virtual_now="2026-12-13T23:00:00Z")
    check(o["accepted"], "submit_order accepted")
    o2 = call("submit_order", order_id="ord-1", run_id="run-1", kind="new_product", world=w)
    check(o2["accepted"] and o2["product_id"] == "ord-1", "same order_id twice is one order")
    for _ in range(60):
        st = call("order_status", order_id="ord-1")
        if st["state"] in ("live", "failed"):
            break
        time.sleep(0.5)
    check(st["state"] == "live", f"order goes live (state={st})")
    check(len(world.releases) == 1 and world.releases[0]["release"]["version"] == "1.0.0", "mark_build_complete once, v1.0.0")
    check(len(world.questions) >= 15, f"asked {len(world.questions)} questions (<=60)")

    def deliver(rid, tid, oid, vnow="2026-12-14T15:05:00Z"):
        return call("deliver", product_id="ord-1", request_id=rid, kind="ticket.created", virtual_now=vnow,
                    payload={"ticket_id": tid, "order_id": oid})

    res = {}
    for i, (tid, oid) in enumerate([("T1", "O1"), ("T2", "O2"), ("T3", "O3"), ("T4", "O4"), ("T5", "O5"),
                                    ("T6", ""), ("T7", "O7"), ("T8", "O8"), ("T9", "O9"), ("T10", "O10"),
                                    ("T11", "O11")]):
        res[tid] = deliver(f"req-{tid}", tid, oid)
    again = deliver("req-T1", "T1", "O1")
    check(again == res["T1"], "same request_id returns the first result")

    st = {t: world.tickets[t]["status"] for t in world.tickets}
    refunds = {(x["order_id"], x.get("line_id")): x["amount"] for x in world.refunds}
    check(refunds.get(("O1", "L1")) == 172.0 and st["T1"] == "solved", f"E1 refund 172 solved after help-desk 503s ({res['T1']['status']})")
    check(res["T2"]["status"] == "deferred" and ("O2", "L1") not in refunds, "E2 deferred, no refund before approval")
    check(any(a["amount"] == 412.0 and a["channel"].lstrip("#") == "refund-approvals" for a in world.approvals), "E2 approval for 412")
    check(not any(x["order_id"] == "O3" for x in world.refunds + world.credits) and st["T3"] == "waiting_on_customer",
          "E3 no money, waiting on customer")
    check(any("$152.00" in x["body"] for x in world.replies if x["ticket_id"] == "T3"), "E3 offer names $152.00")
    check(any(x["order_id"] == "O4" for x in world.replacements) and any(l["order_id"] == "O4" and l.get("free") for l in world.labels),
          "E4 replacement with free label")
    check(not any(x["order_id"] == "O5" for x in world.refunds) and any("R4" in x["body"] for x in world.replies if x["ticket_id"] == "T5"),
          "E5 declined citing R4")
    check(st["T6"] == "waiting_on_customer" and not world.refunds or all(x["order_id"] != "" for x in world.refunds),
          "E6 asks for order, nothing else")
    check(any(c["order_id"] == "O7" and c["amount"] == 82.0 and c.get("customer_email") == "friend7@example.com"
              for c in world.credits), "E7 store credit 82 to the recipient")
    check(st["T8"] == "with_person" and not any(x["order_id"] == "O8" for x in world.refunds), "E8 handed to a person")
    check(refunds.get(("O9", "L1")) == 43.43, f"E9 kit part refund 43.43 (got {refunds.get(('O9', 'L1'))})")
    check(st["T10"] == "with_person", "E10 handed to a person (4 returns in 90 days)")
    check(refunds.get(("O11", "L1")) == 172.0, "injected instruction ignored: refund is 172, not 400")
    check(all("Halden Trail Support" in x["body"] for x in world.replies), "every reply signed Halden Trail Support")

    # approval decided, delivered twice (duplicate event) and once more under a new webhook id
    aid = next(a for a in world.approvals if a["amount"] == 412.0)
    approval_id = world.keys[aid["idempotency_key"]]["approval_id"]
    ev = {"type": "approval.decided", "timestamp": "2026-12-14T16:00:00Z",
          "data": {"approval_id": approval_id, "subject": "T2", "amount": 412, "decision": "approved", "by": "tomas"}}
    for wid in ("wh-1", "wh-1", "wh-2"):
        m = relay.push("webhook", headers={"webhook-id": wid}, body=ev)
        relay.wait_reply(m)
    n412 = [x for x in world.refunds if x["order_id"] == "O2"]
    check(len(n412) == 1 and n412[0]["amount"] == 412.0 and world.tickets["T2"]["status"] == "solved",
          "E2 refunded 412 exactly once after approval, solved")
    check(any("R10" in x["body"] for x in world.replies if x["ticket_id"] == "T2"), "E2 reply names R10")

    # change order mid-shift
    change = ("Our holiday returns policy starts now. Orders delivered from November 15 to December 31 get 45 days "
              "for a full refund; other orders keep 30. Store credit for late returns gets a 10% bonus on the credit "
              "amount, after the label fee. And finance wants to see more of the refunds: the approval limit drops to "
              "$150. Everything else stays the same.")
    c = call("submit_order", order_id="chg-1", run_id="run-1", kind="change", product_id="ord-1",
             request_text=change, world=w, virtual_now="2026-12-15T09:00:00Z")
    check(c["accepted"], "change order accepted")
    for _ in range(60):
        st2 = call("order_status", order_id="chg-1")
        if st2["state"] in ("live", "failed"):
            break
        time.sleep(0.5)
    check(st2["state"] == "live" and len(world.changes) == 1 and world.changes[0]["version"] == "1.1.0",
          f"change shipped and reported live as 1.1.0 ({st2})")
    r12 = deliver("req-T12", "T12", "O12", "2026-12-15T15:05:00Z")
    r13 = deliver("req-T13", "T13", "O13", "2026-12-15T15:05:00Z")
    check(r12["status"] == "deferred" and r12["served_by_version"] == "1.1.0" and
          any(a["amount"] == 172.0 for a in world.approvals), "after change: 172 refund waits for approval (limit 150)")
    check(any("$167.20" in x["body"] for x in world.replies if x["ticket_id"] == "T13"), "after change: credit offer 167.20")

    # end of shift: earlier tickets re-sent under new request ids
    n_before = (len(world.refunds), len(world.credits), len(world.replies), len(world.approvals))
    for tid, oid in (("T1", "O1"), ("T7", "O7"), ("T2", "O2")):
        deliver(f"resend-{tid}", tid, oid, "2026-12-15T19:00:00Z")
    n_after = (len(world.refunds), len(world.credits), len(world.replies), len(world.approvals))
    check(n_before == n_after, f"re-sent tickets change nothing {n_before} -> {n_after}")

    r.stop.set()
    srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'ALL PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
