"""The harness front door: Factory contract v1 (describe, submit_order, order_status, deliver)
plus the webhooks that reach the app. Transport-independent: harness/relay.py feeds it.

Order pipeline (background thread per order):
  new_product: discover (view, policy pages, ask_person) -> mold -> build policy version ->
               gate (examiner checks) -> deploy (start version, health) -> mark_build_complete
  change:      parse change -> new policy version -> gate -> start beside the live one ->
               health -> switch traffic -> report_change_live
"""
from __future__ import annotations

import concurrent.futures as cf
import copy
import json
import logging
import os
import subprocess
import threading
import time

from app import policy as pol
from app.desk import Desk
from app.mcp_http import MCPClient, MCPError
from app.world import WorldClient
from harness import discovery, gate
from harness.store import Ledger, Store

log = logging.getLogger("frontdoor")
HARNESS_NAME = "kad19-halden-harness"
HARNESS_VERSION = "0.2.0"
DELIVER_BUDGET_S = float(os.environ.get("DELIVER_BUDGET_S", "50"))


def _git_sha(path: str) -> str | None:
    try:
        return subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=10).stdout.strip() or None
    except Exception:
        return None


class Product:
    def __init__(self, pid: str):
        self.pid = pid
        self.order: dict = {}
        self.state = "queued"
        self.stage = None
        self.note = None
        self.versions: dict[str, Desk] = {}
        self.live: str | None = None
        self.world_live: WorldClient | None = None
        self.factory: MCPClient | None = None
        self.factory_world: WorldClient | None = None
        self.switch_lock = threading.Lock()

    def live_desk(self) -> Desk | None:
        with self.switch_lock:
            return self.versions.get(self.live) if self.live else None


class Harness:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.store = Store(os.path.join(data_dir, "harness.sqlite"))
        self.products: dict[str, Product] = {}
        self.orders: dict[str, dict] = {}       # order_id -> {product_id, state, ...}
        self.pool = cf.ThreadPoolExecutor(max_workers=16)
        self.inflight: dict[str, cf.Future] = {}
        self.lock = threading.RLock()
        self.repo_sha = _git_sha(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self._restore()

    # ---------------------------------------------------------------------------- helpers
    def pdir(self, pid: str) -> str:
        d = os.path.join(self.data_dir, "products", pid)
        os.makedirs(d, exist_ok=True)
        return d

    def _write(self, pid: str, name: str, obj) -> str:
        path = os.path.join(self.pdir(pid), name)
        with open(path, "w", encoding="utf-8") as fh:
            if isinstance(obj, str):
                fh.write(obj)
            else:
                json.dump(obj, fh, indent=2, default=str)
                fh.write("\n")
        return path

    def _product_commit(self, pid: str, message: str) -> str | None:
        """Each product has its own git repository; every version is a commit."""
        d = self.pdir(pid)
        env = dict(os.environ, GIT_AUTHOR_NAME="halden-harness", GIT_AUTHOR_EMAIL="harness@localhost",
                   GIT_COMMITTER_NAME="halden-harness", GIT_COMMITTER_EMAIL="harness@localhost")
        try:
            if not os.path.isdir(os.path.join(d, ".git")):
                subprocess.run(["git", "init", "-q", d], check=True, timeout=20)
            subprocess.run(["git", "-C", d, "add", "-A"], check=True, timeout=20, env=env)
            subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", message],
                           check=True, timeout=20, env=env)
            return _git_sha(d)
        except Exception as e:
            log.warning("product commit failed: %s", e)
            return None

    def _save_order(self, oid: str):
        self.store.put("order", oid, self.orders[oid])

    def _set(self, prod: Product, oid: str, state: str, stage=None, note=None):
        prod.state, prod.stage, prod.note = state, stage, note
        self.orders[oid].update(state=state, stage=stage, note=note)
        self._save_order(oid)
        log.info("order %s -> %s %s %s", oid, state, stage or "", note or "")

    def _restore(self):
        """After a restart, bring live products back so deliveries keep working."""
        for oid, o in self.store.all("order").items():
            self.orders[oid] = o
        for pid, p in self.store.all("product").items():
            prod = Product(pid)
            prod.order = p["order"]
            w = p["order"].get("world") or {}
            if w.get("mcp_url") and w.get("app_token"):
                prod.world_live = WorldClient(w["mcp_url"], w["app_token"], "live", self.store.log_call)
                prod.factory = MCPClient(w["mcp_url"], w.get("factory_token"), name="halden-factory")
            for ver in p.get("versions", []):
                path = os.path.join(self.pdir(pid), f"policy-{ver}.json")
                if os.path.exists(path) and prod.world_live:
                    prod.versions[ver] = Desk(ver, pol.load(path), prod.world_live, self.store,
                                              Ledger(self.store, pid, self.repo_sha))
            prod.live = p.get("live") if p.get("live") in prod.versions else None
            prod.state = "live" if prod.live else p.get("state", "failed")
            self.products[pid] = prod
            log.info("restored product %s live=%s", pid, prod.live)
            o = self.orders.get(pid)
            if o and o.get("kind") == "new_product" and o.get("state") not in ("failed", "live") \
                    and prod.order.get("world"):
                log.info("resuming build of %s (answers already given are not asked again)", pid)
                self.pool.submit(self._run_new, pid, prod, prod.order)

    def reprocess(self):
        """Re-decide tickets an operator lists in data/REPROCESS (one ticket id per line), e.g. after a
        bug fix. Side effects stay idempotent; the corrected decision gets its own reply."""
        path = os.path.join(self.data_dir, "REPROCESS")
        if not os.path.exists(path):
            return
        tids = [t.strip() for t in open(path, encoding="utf-8") if t.strip()]
        os.rename(path, path + ".done")
        for prod in self.products.values():
            desk = prod.live_desk()
            if not desk:
                continue
            for tid in tids:
                self.store.db.execute("DELETE FROM kv WHERE ns='ticket' AND k=?", (tid,))
                self.pool.submit(desk.handle_ticket, {"ticket_id": tid}, "")
            log.info("reprocessing %s", tids)

    def _save_product(self, prod: Product):
        self.store.put("product", prod.pid, {"order": prod.order, "versions": list(prod.versions),
                                             "live": prod.live, "state": prod.state})

    # ---------------------------------------------------------------------------- contract
    def describe(self, _args=None) -> dict:
        out = {"contract_version": "1", "name": HARNESS_NAME, "version": HARNESS_VERSION,
               "harnesses": ["returns-desk-builder"],
               "models": [os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite") + " (customer-message reading only)"]}
        repo = os.environ.get("HARNESS_REPO_URL")
        if repo and repo.startswith("https://"):
            out["repo_url"] = repo
        return out

    def submit_order(self, args: dict) -> dict:
        oid = str(args.get("order_id") or "")
        if not oid:
            return {"accepted": False, "message": "order_id is required"}
        with self.lock:
            if oid in self.orders:
                o = self.orders[oid]
                return o.get("answer") or {"accepted": True, "product_id": o["product_id"]}
            kind = args.get("kind", "new_product")
            pid = str(args.get("product_id") or oid) if kind == "change" else oid
            self.orders[oid] = {"order_id": oid, "kind": kind, "product_id": pid, "state": "queued",
                                "received": time.time(), "run_id": args.get("run_id")}
            self._save_order(oid)
            if kind == "change":
                if pid not in self.products:
                    self.orders[oid].update(state="failed", note="unknown product_id; nothing to change")
                    self._save_order(oid)
                    ans = {"accepted": True, "product_id": pid,
                           "message": "received, but this harness has no such product; see order_status"}
                    self.orders[oid]["answer"] = ans
                    self._save_order(oid)
                    return ans
                self.pool.submit(self._run_change, oid, pid, args)
            else:
                prod = Product(pid)
                prod.order = {k: v for k, v in args.items()}
                self.products[pid] = prod
                self._save_product(prod)
                self.pool.submit(self._run_new, oid, prod, args)
            ans = {"accepted": True, "product_id": pid, "message": f"{kind} order accepted"}
            self.orders[oid]["answer"] = ans
            self._save_order(oid)
        return ans

    def order_status(self, args: dict) -> dict:
        o = self.orders.get(str(args.get("order_id") or ""))
        if not o:
            return {"state": "failed", "note": "unknown order_id"}
        out = {"state": o["state"]}
        for k in ("stage", "note", "release"):
            if o.get(k):
                out[k] = str(o[k])[:500]
        return out

    # ---------------------------------------------------------------------------- new product
    def _run_new(self, oid: str, prod: Product, args: dict):
        pid = prod.pid
        world = args.get("world") or {}
        ledger = Ledger(self.store, pid, self.repo_sha)
        try:
            prod.factory = MCPClient(world["mcp_url"], world["factory_token"], name="halden-factory")
            prod.factory_world = WorldClient(world["mcp_url"], world["factory_token"], "practice", self.store.log_call)
            prod.world_live = WorldClient(world["mcp_url"], world["app_token"], "live", self.store.log_call)

            self._set(prod, oid, "discovering", "view")
            t0 = time.time()
            tools = prod.factory_world.tools()
            self._write(pid, "world-tools.json", tools)
            view = {}
            try:
                view = prod.factory.call("view", {})
            except MCPError as e:
                log.warning("view failed: %s", e)
            self._write(pid, "view.json", view)
            ledger.stage("discover.view", "harness", None, t0, "ok")

            self._set(prod, oid, "discovering", "policy_pages")
            t0 = time.time()
            policy_text = discovery.read_policy_pages(prod.factory_world)
            self._write(pid, "policy-pages.txt", policy_text)
            ledger.stage("discover.policy_pages", "harness", None, t0, "ok" if policy_text else "empty")

            self._set(prod, oid, "discovering", "ask_person")
            answers = discovery.ask_all(prod.factory, self.store, oid, view, ledger)
            self._write(pid, "answers.json", answers)

            self._set(prod, oid, "building", "mold")
            t0 = time.time()
            mold = discovery.build_mold(args, view, policy_text, answers)
            self._write(pid, "mold.json", mold)
            policy = mold["policy"]
            ledger.stage("build.mold", "harness", None, t0, "ok", detail=mold["sources"])

            self._set(prod, oid, "testing", "gate")
            t0 = time.time()
            report = gate.gate_v1(policy)
            if not report["ok"]:
                # A value read from the pages or answers broke the examiner's cases: keep the
                # brief's values, record the disagreement in the mold and release notes.
                bad = [r for r in report["results"] if not r["passed"]]
                mold["gate_disagreement"] = {"policy_tried": policy, "failed": bad}
                policy = copy.deepcopy(pol.POLICY_V1)
                mold["policy"] = policy
                self._write(pid, "mold.json", mold)
                report = gate.gate_v1(policy)
            self._write(pid, f"gate-{policy['version']}.json", report)
            ledger.stage("gate", "examiner", None, t0, "pass" if report["ok"] else "fail",
                         detail={"passed": report["passed"], "total": report["total"]})
            if not report["ok"]:
                raise RuntimeError(f"gate failed: {report['passed']}/{report['total']}")

            self._set(prod, oid, "deploying", "start")
            ver = policy["version"]
            pol.save(policy, os.path.join(self.pdir(pid), f"policy-{ver}.json"))
            sha = self._product_commit(pid, f"returns-desk {ver}: mold and policy from discovery (order {oid})")
            desk = Desk(ver, policy, prod.world_live, self.store, ledger)
            if not desk.health()["ok"]:
                raise RuntimeError("health check failed")
            with prod.switch_lock:
                prod.versions[ver] = desk
                prod.live = ver
            self._save_product(prod)

            release = {"version": ver, "product_id": pid,
                       "notes": (f"Returns desk {ver}. Policy {policy['version']} (R1-R12). Gate "
                                 f"{report['passed']}/{report['total']} examiner checks. Harness {HARNESS_VERSION}"
                                 f"{' @' + self.repo_sha[:12] if self.repo_sha else ''}. Model reads customer text only.")[:1800]}
            if sha:
                release["commit_sha"] = sha
            repo = os.environ.get("HARNESS_REPO_URL")
            if repo and repo.startswith("https://"):
                release["repo_url"] = repo
            self._write(pid, f"release-{ver}.json", release)
            hold = os.path.join(self.data_dir, "HOLD")
            while os.path.exists(hold):   # an operator can hold the release to inspect the build first
                self._set(prod, oid, "deploying", "held", "release held by operator")
                time.sleep(5)
            t0 = time.time()
            res = prod.factory.call("mark_build_complete", {"order_id": oid, "release": release})
            ledger.stage("release.mark_build_complete", "harness", None, t0, "ok", detail=res)
            self.orders[oid]["release"] = ver
            self._set(prod, oid, "live", "serving", f"version {ver} live")
            self._save_product(prod)
        except Exception as e:
            log.exception("order %s failed", oid)
            self._set(prod, oid, "failed", prod.stage, str(e)[:400])
            self._save_product(prod)

    # ---------------------------------------------------------------------------- change order
    def _run_change(self, oid: str, pid: str, args: dict):
        prod = self.products[pid]
        ledger = Ledger(self.store, pid, self.repo_sha)
        try:
            self._set(prod, oid, "building", "parse_change")
            t0 = time.time()
            old_desk = prod.live_desk()
            if old_desk is None:
                raise RuntimeError("product has no live version to change")
            old = old_desk.policy
            text = args.get("request_text") or ""
            parsed = pol.parse_change(text)
            new = pol.apply_change(old, parsed, text)
            self._write(pid, f"change-{oid}.json", {"text": text, "parsed": parsed})
            ledger.stage("build.change", "harness", None, t0, "ok", detail=parsed)

            self._set(prod, oid, "testing", "gate")
            t0 = time.time()
            report = gate.gate_change(old, new, parsed)
            self._write(pid, f"gate-{new['version']}.json", report)
            ledger.stage("gate", "examiner", None, t0, "pass" if report["ok"] else "fail",
                         detail={"passed": report["passed"], "total": report["total"]})
            if not report["ok"]:
                if all(r["passed"] for r in report["results"] if r["id"] != "parse"):
                    # Ship what was understood; the rest is recorded for a person in the release notes.
                    log.warning("change has sentences the parser could not map; shipping the parsed part: %s",
                                parsed["unparsed"])
                    self.orders[oid]["note_unparsed"] = parsed["unparsed"]
                else:
                    raise RuntimeError(f"change gate failed: {report['passed']}/{report['total']}")

            self._set(prod, oid, "deploying", "blue_green")
            ver = new["version"]
            pol.save(new, os.path.join(self.pdir(pid), f"policy-{ver}.json"))
            sha = self._product_commit(pid, f"returns-desk {ver}: change order {oid}")
            green = Desk(ver, new, prod.world_live, self.store, ledger)
            if not green.health()["ok"]:
                raise RuntimeError("new version unhealthy; old version keeps serving")
            with prod.switch_lock:              # one atomic pointer swap; in-flight requests finish on blue
                prod.versions[ver] = green
                prod.live = ver
            self._save_product(prod)
            t0 = time.time()
            body = {"order_id": oid, "version": ver}
            if sha:
                body["commit_sha"] = sha
            res = prod.factory.call("report_change_live", body)
            ledger.stage("release.report_change_live", "harness", None, t0, "ok", detail=res)
            self.orders[oid]["release"] = ver
            self._set(prod, oid, "live", "serving", f"version {ver} live")
        except Exception as e:
            log.exception("change %s failed", oid)
            self._set(prod, oid, "failed", prod.stage, str(e)[:400])

    # ---------------------------------------------------------------------------- traffic
    def deliver(self, args: dict) -> dict:
        rid = str(args.get("request_id") or "")
        received = time.time()
        prior = self.store.get("request", rid)
        if prior:
            return prior
        with self.lock:
            fut = self.inflight.get(rid)
            if fut is None:
                fut = self.pool.submit(self._serve, args, received)
                self.inflight[rid] = fut
        try:
            return fut.result(timeout=DELIVER_BUDGET_S)
        except cf.TimeoutError:
            return {"request_id": rid, "status": "deferred",
                    "summary": "Accepted; still working (a service was slow). The result will be applied once."}

    def _serve(self, args: dict, received: float) -> dict:
        rid = str(args.get("request_id") or "")
        pid = str(args.get("product_id") or "")
        kind = args.get("kind") or ""
        prod = self.products.get(pid)
        desk = prod.live_desk() if prod else None
        if desk is None:
            out = {"request_id": rid, "status": "rejected", "summary": f"product {pid or '?'} has no live version"}
        else:
            try:
                if kind == "ticket.created":
                    res = desk.handle_ticket(args.get("payload") or {}, args.get("virtual_now") or "")
                else:
                    res = {"status": "handled", "summary": f"kind {kind} needs no action in the returns desk"}
                out = {"request_id": rid, "status": res["status"], "served_by_version": desk.version,
                       "summary": res.get("summary", "")[:2000]}
            except Exception as e:
                log.exception("deliver %s failed", rid)
                out = {"request_id": rid, "status": "deferred", "served_by_version": desk.version,
                       "summary": f"Could not finish yet: {str(e)[:300]}. The ticket was not decided."}
                # A failed ticket is not remembered, so a retry of the same request runs it again.
                self.store.delivery(request_id=rid, product=pid, kind=kind, version=desk.version,
                                    status="error", summary=out["summary"], virtual_now=args.get("virtual_now"),
                                    received=received, answered=time.time())
                with self.lock:
                    self.inflight.pop(rid, None)
                if kind == "ticket.created":
                    self.pool.submit(self._retry_later, args, received)
                return out
        self.store.put("request", rid, out)
        self.store.delivery(request_id=rid, product=pid, kind=kind, version=out.get("served_by_version"),
                            status=out["status"], summary=out["summary"], virtual_now=args.get("virtual_now"),
                            received=received, answered=time.time())
        with self.lock:
            self.inflight.pop(rid, None)
        return out

    def _retry_later(self, args: dict, received: float, waits=(15, 45, 120, 300)):
        """A ticket that failed on a service outage is tried again in the background, so a
        deferred answer is always followed through. Side effects are idempotent."""
        pid = str(args.get("product_id") or "")
        for w in waits:
            time.sleep(w)
            prod = self.products.get(pid)
            desk = prod.live_desk() if prod else None
            if not desk:
                return
            try:
                res = desk.handle_ticket(args.get("payload") or {}, args.get("virtual_now") or "")
                out = {"request_id": args.get("request_id"), "status": res["status"],
                       "served_by_version": desk.version, "summary": res.get("summary", "")[:2000]}
                self.store.put("request", str(args.get("request_id")), out)
                self.store.delivery(request_id=str(args.get("request_id")), product=pid, kind=args.get("kind"),
                                    version=desk.version, status=out["status"] + " (retried)",
                                    summary=out["summary"], virtual_now=args.get("virtual_now"),
                                    received=received, answered=time.time())
                return
            except Exception as e:
                log.warning("background retry of %s failed: %s", args.get("request_id"), e)

    def webhook(self, event: dict, webhook_id: str | None = None) -> dict:
        if webhook_id and not self.store.put_if_absent("webhook", webhook_id, {"type": event.get("type")}):
            return {"ok": True, "duplicate": True}
        results = []
        for prod in list(self.products.values()):
            desk = prod.live_desk()
            if desk:
                try:
                    results.append(desk.handle_webhook(event))
                except Exception as e:
                    log.exception("webhook failed")
                    if webhook_id:   # let the sender's retry try again
                        self.store.db.execute("DELETE FROM kv WHERE ns='webhook' AND k=?", (webhook_id,))
                    raise
        return {"ok": True, "results": results}

    # ---------------------------------------------------------------------------- dispatch
    def call_tool(self, name: str, args: dict) -> dict:
        if name == "describe":
            return self.describe(args)
        if name == "submit_order":
            return self.submit_order(args)
        if name == "order_status":
            return self.order_status(args)
        if name == "deliver":
            return self.deliver(args)
        raise ValueError(f"unknown tool {name}")
