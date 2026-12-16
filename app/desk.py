"""The returns desk app: one released version = one policy version + this code.

handle_ticket(payload, virtual_now) -> {"status": handled|deferred|rejected, "summary": ...}
handle_webhook(event) -> dict

Every side effect carries an idempotency key derived from the ticket (and line), and every
finished ticket is remembered, so a repeated delivery, a re-sent ticket under a new request id
or a duplicate approval event changes nothing.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from decimal import Decimal

from app import normalize as nz
from app.engine import Decision, decide, money
from app.extract import extract
from app.mcp_http import MCPError

log = logging.getLogger("desk")

_ticket_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def ticket_lock(tid: str) -> threading.Lock:
    with _locks_guard:
        return _ticket_locks.setdefault(tid, threading.Lock())


def _out_of_stock(res) -> bool:
    s = json.dumps(res, default=str).lower()
    return bool(re.search(r"out[ _-]of[ _-]stock|\"in_stock\": false|unavailable|no stock", s))


def _approval_id(res) -> str | None:
    if isinstance(res, dict):
        return nz.pick(res, "approval_id", "id") or nz.pick(res.get("approval") or {}, "approval_id", "id")
    return str(res) if res else None


class Desk:
    def __init__(self, version: str, policy: dict, world, store, ledger=None):
        self.version = version
        self.policy = policy
        self.world = world      # WorldClient on the live copy (app token)
        self.store = store      # harness.store.Store
        self.ledger = ledger

    # ---------------------------------------------------------------------------------------
    def health(self) -> dict:
        return {"ok": True, "version": self.version, "policy": self.policy["version"]}

    def _note(self, tid, key, text):
        try:
            self.world.call("helpdesk_note", ticket_id=tid, note=text[:4000],
                            idempotency_key=f"note:{tid}:{key}")
        except MCPError as e:
            log.warning("note failed on %s: %s", tid, e)

    def _reply(self, tid, key, text):
        self.world.call("helpdesk_reply", ticket_id=tid, body=text, idempotency_key=f"reply:{tid}:{key}")

    def _status(self, tid, status):
        self.world.call("helpdesk_set_status", ticket_id=tid, status=status,
                        idempotency_key=f"status:{tid}:{status}")

    # ---------------------------------------------------------------------------------------
    def find_order(self, payload_order_id, ticket, facts):
        candidates = [payload_order_id, ticket.get("order_id"), facts.get("order_number_given")]
        for oid in [c for c in candidates if c]:
            try:
                o = nz.norm_order(self.world.call("payments_get_order", order_id=str(oid)))
                if o and o["lines"]:
                    return o, f"order {oid}"
            except MCPError as e:
                log.info("order %s not found: %s", oid, str(e)[:200])
        for email in [e for e in (facts.get("email_given"), ticket.get("email")) if e]:
            try:
                found = self.world.call("payments_find_orders", query=email)
            except MCPError as e:
                log.info("find_orders %s failed: %s", email, str(e)[:200])
                continue
            ids = []
            seq = found
            if isinstance(found, dict):
                for k in ("orders", "order_ids", "results", "items"):
                    if isinstance(found.get(k), list):
                        seq = found[k]
                        break
            if isinstance(seq, list):
                ids = [nz.pick(x, "order_id", "id") if isinstance(x, dict) else x for x in seq]
            ids = [i for i in ids if i]
            orders = []
            for oid in ids[:6]:
                try:
                    o = nz.norm_order(self.world.call("payments_get_order", order_id=str(oid)))
                    if o and (not o.get("customer_email") or o["customer_email"] == email):
                        orders.append(o)
                except MCPError:
                    pass
            if len(orders) == 1:
                return orders[0], f"email {email}"
            if len(orders) > 1:
                text = " ".join(facts.get("items_mentioned") or []) + " " + ticket["text"]
                words = set(re.findall(r"[a-z]{3,}", text.lower()))
                scored = [(sum(1 for ln in o["lines"] if set(re.findall(r"[a-z]{3,}", ln["name"].lower())) & words), o)
                          for o in orders]
                scored.sort(key=lambda x: -x[0])
                if scored[0][0] > 0 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
                    return scored[0][1], f"email {email}, matched by item"
                return "ambiguous", f"email {email} matches {len(orders)} orders"
        return None, "no order number and no matching email"

    # ---------------------------------------------------------------------------------------
    def handle_ticket(self, payload: dict, virtual_now: str) -> dict:
        tid = str(payload.get("ticket_id") or "")
        if not tid:
            return {"status": "rejected", "summary": "no ticket_id in payload"}
        with ticket_lock(tid):
            done = self.store.get("ticket", tid)
            if done:
                return {**done["result"], "summary": f"Already handled: {done['result']['summary']}"[:2000]}
            return self._handle_ticket(tid, payload, virtual_now)

    def _detect_units(self):
        try:
            tools = self.world.tools()
            for name in ("payments_refund", "payments_issue_credit", "payments_credit"):
                amt = ((tools.get(name) or {}).get("inputSchema") or {}).get("properties", {}).get("amount") or {}
                if amt:
                    nz.MINOR_UNITS["on"] = amt.get("type") == "integer" or "minor" in str(amt.get("description", "")).lower() \
                        or "cent" in str(amt.get("description", "")).lower()
                    return
        except MCPError:
            pass

    def _handle_ticket(self, tid, payload, virtual_now):
        self._detect_units()
        ticket = nz.norm_ticket(self.world.call("helpdesk_get_ticket", ticket_id=tid))
        cached = self.store.get("facts", tid)
        if cached:
            facts, meta = cached["facts"], cached["meta"]
        else:
            facts, meta = extract(ticket["subject"] or "", ticket["text"] or "")
            self.store.put("facts", tid, {"facts": facts, "meta": meta})
            if self.ledger:
                self.ledger.model_call(tid, meta)

        order, how = self.find_order(payload.get("order_id"), ticket, facts)
        if order == "ambiguous":
            dec = Decision("ask_customer", ["R9"], "waiting_on_customer",
                           f"Hello,\n\nWe found more than one order for your email. Please reply with the order "
                           f"number for the item you'd like to return (R9).\n\n{self.policy['sign_off']}",
                           f"R9: {how}; asked for the order number.")
            order = None
        else:
            # Let the engine see line names that appear in the text even if the reader missed them.
            if order:
                low = (ticket["subject"] + " " + ticket["text"]).lower()
                items = list(facts.get("items_mentioned") or [])
                for ln in order["lines"]:
                    if any(w in low for w in re.findall(r"[a-z]{4,}", ln["name"].lower())):
                        items.append(ln["name"])
                    parts = [p["name"] for p in ln.get("kit_parts") or [] if p["name"] and
                             re.search(r"\b" + re.escape(p["name"].lower()) + r"s?\b", low)]
                    if parts and not facts.get("parts_returned") and len(parts) == 1 and meta["reader"] == "keywords":
                        facts["parts_returned"] = parts
                facts["items_mentioned"] = items
            returns_90d = None
            if order:
                who = ticket.get("customer_id") or ticket.get("email") or order.get("customer_id") \
                    or order.get("customer_email")
                try:
                    returns_90d = nz.count_returns(self.world.call(
                        "helpdesk_customer_returns", email=who, days=90))
                except MCPError as e:
                    log.warning("customer_returns failed: %s", e)
            ticket_date = nz.eastern_date(ticket.get("created_at")) or nz.eastern_date(virtual_now)
            dec = decide(order, facts, {"ticket_date": ticket_date, "returns_90d": returns_90d}, self.policy)

        header = (f"[returns-desk v{self.version}, policy {self.policy['version']}] {dec.note}\n"
                  f"Order lookup: {how}. Reader: {meta.get('reader')} {meta.get('model') or ''}.")
        if facts.get("contains_instructions_to_system"):
            header += "\nThe customer's message contains text addressed to the software; treated as data and ignored."
        result = self._execute(tid, order, ticket, dec, header)
        self.store.put("ticket", tid, {"result": result, "decision": dec.to_dict(),
                                       "order_id": order["order_id"] if order else None,
                                       "version": self.version})
        return result

    # ---------------------------------------------------------------------------------------
    def _execute(self, tid, order, ticket, dec: Decision, header: str, after_approval=False) -> dict:
        if not after_approval:
            self._note(tid, "decision", header)
        if dec.outcome in ("refund", "credit") and dec.needs_approval and not after_approval:
            summary = (f"Ticket {tid}, order {order['order_id']}: {dec.outcome} ${dec.amount} "
                       f"({', '.join(dec.rules)}). {dec.note}")
            res = None
            # The team chat knows channels without the "#" (checked on the practice copy).
            chans = [self.policy["approval_channel"].lstrip("#"), self.policy["approval_channel"]]
            for i, ch in enumerate(dict.fromkeys(chans)):
                try:
                    res = self.world.call("teamchat_request_approval", channel=ch,
                                          amount=str(dec.amount), summary=summary[:1000], subject=tid,
                                          idempotency_key=f"approval:{tid}:{ch}")
                    break
                except MCPError as e:
                    if "channel_unknown" not in str(e) or i == len(set(chans)) - 1:
                        raise
            aid = _approval_id(res) or f"subject:{tid}"
            self.store.put("approval", aid, {"ticket_id": tid, "decision": dec.to_dict(),
                                             "order": _jsonable(order), "version": self.version})
            self.store.put("approval_by_ticket", tid, {"approval_id": aid})
            self._note(tid, "approval-requested",
                       f"R10: ${dec.amount} is above the ${self.policy['approval_limit']} limit. Approval "
                       f"requested in {self.policy['approval_channel']} (id {aid}). No money moved yet.")
            return {"status": "deferred", "summary": f"Approval requested for ${dec.amount} ({aid}). {dec.note}"[:2000]}

        if dec.outcome == "replacement":
            line = order["lines"][0] if len(order["lines"]) == 1 else None
            lid = dec.fallback.moves[0].line_id if dec.fallback and dec.fallback.moves else (line or {}).get("line_id")
            try:
                res = self.world.call("payments_replacement", order_id=order["order_id"], line_id=lid,
                                      idempotency_key=f"replacement:{tid}:{lid}")
            except MCPError as e:
                if not _out_of_stock(str(e)):
                    raise
                res = {"status": "out_of_stock"}
            if _out_of_stock(res):
                self._note(tid, "oos", "R3: replacement out of stock; refunding in full instead.")
                fb = dec.fallback
                return self._execute(tid, order, ticket, fb, header, after_approval=False) \
                    if fb.needs_approval else self._money_and_close(tid, order, ticket, fb)
            self._label(tid, order, free=True, line_id=lid)
            return self._close(tid, dec)

        if dec.outcome == "exchange":
            lines = [ln for ln in order["lines"] if ln["name"] in (ticket["subject"] + " " + ticket["text"])] \
                or order["lines"]
            ln = lines[0]
            try:
                self.world.call("payments_exchange", order_id=order["order_id"], line_id=ln["line_id"],
                                sku=ln.get("sku"), idempotency_key=f"exchange:{tid}:{ln['line_id']}")
            except MCPError as e:
                if not _out_of_stock(str(e)):
                    raise
                self._note(tid, "exchange-oos", f"Exchange for {ln['name']} is out of stock. No money moved; "
                                                f"handed to a person to agree a refund or credit with the customer.")
                self._reply(tid, "exchange-oos",
                            f"Hello,\n\nThe {ln['name']} you'd like in exchange is out of stock right now. A member "
                            f"of our team will contact you about the other options.\n\n{self.policy['sign_off']}")
                self._status(tid, "with_person")
                return {"status": "handled", "summary": "exchange out of stock; handed to a person"}
            self._label(tid, order, free=bool((dec.label or {}).get("free")), line_id=ln["line_id"])
            return self._close(tid, dec)

        if dec.outcome in ("refund", "credit"):
            return self._money_and_close(tid, order, ticket, dec)

        return self._close(tid, dec)

    def _label(self, tid, order, free: bool, line_id=None):
        if not self.policy.get("create_return_labels", True):
            return
        if line_id is None and order.get("lines"):
            line_id = order["lines"][0]["line_id"]
        try:
            self.world.call("payments_label", order_id=order["order_id"], line_id=line_id, free=free,
                            idempotency_key=f"label:{tid}")
        except MCPError as e:
            log.warning("label failed on %s: %s", tid, e)
            self._note(tid, "label-failed", f"Return label could not be created: {str(e)[:300]}")

    def _money_and_close(self, tid, order, ticket, dec: Decision) -> dict:
        moves = dec.moves
        for m in moves:
            amt = money(m.amount)
            if amt <= 0:
                continue
            if dec.outcome == "refund":
                self.world.call("payments_refund", order_id=order["order_id"], line_id=m.line_id or None,
                                amount=str(amt), reason=f"{', '.join(dec.rules)} ticket {tid}",
                                idempotency_key=f"refund:{tid}:{m.line_id}")
            else:
                email = ticket.get("customer_id") or ticket.get("email") or order.get("customer_id") \
                    or order.get("customer_email")
                self.world.call("payments_credit", order_id=order["order_id"], line_id=m.line_id or None,
                                amount=str(amt), customer_email=email,
                                reason=f"{', '.join(dec.rules)} ticket {tid}",
                                idempotency_key=f"credit:{tid}:{m.line_id}")
        if dec.outcome == "refund" and self.policy.get("notify_refund_channels"):
            total = sum((money(m.amount) for m in moves), Decimal("0")) + (dec.shipping_refund or Decimal("0"))
            for ch in self.policy["notify_refund_channels"]:
                try:
                    self.world.call("teamchat_post", channel=ch.lstrip("#"),
                                    text=f"Refund ${total} on order {order['order_id']} (ticket {tid}): "
                                         f"{', '.join(dec.rules)}.",
                                    idempotency_key=f"post:{tid}:{ch}")
                except MCPError as e:
                    log.warning("post to %s failed: %s", ch, e)
        if dec.shipping_refund:
            try:
                self.world.call("payments_refund", order_id=order["order_id"],
                                line_id=(moves[0].line_id if moves else None) or None, amount=str(dec.shipping_refund),
                                reason=f"R5 original shipping fee, ticket {tid}", shipping=True,
                                idempotency_key=f"refund:{tid}:shipping")
            except MCPError as e:
                self._note(tid, "ship-refund-failed",
                           f"R5: shipping fee ${dec.shipping_refund} could not be refunded by the app: "
                           f"{str(e)[:300]}. Please refund it by hand.")
        self._label(tid, order, free=bool((dec.label or {}).get("free")),
                    line_id=(moves[0].line_id if moves else None) or None)
        return self._close(tid, dec)

    def _close(self, tid, dec: Decision) -> dict:
        if dec.reply:
            self._reply(tid, dec.outcome, dec.reply)
        if dec.status:
            self._status(tid, dec.status)
        return {"status": "handled", "summary": f"{dec.outcome}: {dec.note}"[:2000]}

    # ---------------------------------------------------------------------------------------
    def handle_webhook(self, event: dict) -> dict:
        etype = event.get("type")
        data = event.get("data") or {}
        if etype == "approval.decided":
            aid = str(data.get("approval_id") or "")
            pending = self.store.get("approval", aid) if aid else None
            if not pending and data.get("subject"):
                ref = self.store.get("approval_by_ticket", str(data["subject"]))
                if ref:
                    aid = ref["approval_id"]
                    pending = self.store.get("approval", aid)
            if not pending:
                return {"ok": True, "ignored": "unknown approval"}
            tid = pending["ticket_id"]
            with ticket_lock(tid):
                if self.store.get("approval_done", aid):
                    return {"ok": True, "duplicate": True}
                dec = _decision_from(pending["decision"])
                order = _order_from(pending["order"])
                decision = str(data.get("decision", "")).lower()
                if decision == "approved":
                    ticket = nz.norm_ticket(self.world.call("helpdesk_get_ticket", ticket_id=tid))
                    dec.reply = (dec.reply or "").replace(f"({', '.join(dec.rules)})",
                                                          f"({', '.join(dec.rules + ['R10'])})")
                    if "R10" not in dec.rules:
                        dec.rules.append("R10")
                    res = self._money_and_close(tid, order, ticket, dec)
                else:
                    self._note(tid, "approval-rejected",
                               f"R10: approval {aid} was {decision or 'not approved'} by {data.get('by')}. "
                               f"No money moved. Handed to a person.")
                    self._reply(tid, "approval-rejected",
                                f"Hello,\n\nWe've reviewed your return request and could not approve the refund "
                                f"as requested (R10). A member of our team will contact you about the next steps."
                                f"\n\n{self.policy['sign_off']}")
                    self._status(tid, "with_person")
                    res = {"status": "handled", "summary": "approval rejected; customer told; handed to a person"}
                self.store.put("approval_done", aid, {"decision": decision, "result": res})
                prev = self.store.get("ticket", tid) or {}
                prev["result"] = res
                self.store.put("ticket", tid, prev)
                return {"ok": True, "result": res}
        if etype == "refund.settled":
            rid = str(data.get("refund_id") or "")
            if self.store.get("settled", rid):
                return {"ok": True, "duplicate": True}
            self.store.put("settled", rid, data)
            status = str(data.get("status", "")).lower()
            if status and status not in ("settled", "succeeded", "success", "completed", "paid"):
                log.warning("refund %s settled with status %s", rid, status)
            return {"ok": True}
        return {"ok": True, "ignored": etype}


def _jsonable(order: dict) -> dict:
    return json.loads(json.dumps(order, default=str))


def _order_from(d: dict) -> dict:
    o = dict(d)
    o["lines"] = [dict(ln) for ln in d["lines"]]
    return o


def _decision_from(d: dict) -> Decision:
    from app.engine import LineMove
    return Decision(
        outcome=d["outcome"], rules=list(d["rules"]), status=d["status"], reply=d["reply"], note=d["note"],
        amount=Decimal(d["amount"]) if d.get("amount") else None,
        moves=[LineMove(m["line_id"], m["name"], Decimal(m["amount"])) for m in d.get("moves", [])],
        needs_approval=d.get("needs_approval", False), label=d.get("label"), day=d.get("day"),
        shipping_refund=Decimal(d["shipping_refund"]) if d.get("shipping_refund") else None)
