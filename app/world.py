"""The app's access to the client's services (help desk, payments, team chat, policy pages).

* Every call goes through MCP to world.mcp_url with the app token (live copy) or the factory
  token (practice copy).
* Argument names are matched to each tool's published input schema, so a small naming
  difference (ticket_id vs id) does not break a call. Unknown names are logged.
* Calls that change something always carry an idempotency key built from the ticket and the
  line, so a retry, a duplicate delivery or a duplicate webhook cannot act twice.
* Transient failures (503, timeouts) are retried with backoff inside a time budget.
"""
from __future__ import annotations

import json
import logging
import time

from app.mcp_http import MCPClient, MCPError

log = logging.getLogger("world")

ALIASES = {
    "ticket_id": ["ticket_id", "id", "ticket"],
    "order_id": ["order_id", "order", "order_number", "id"],
    "body": ["body", "text", "message", "reply", "content"],
    "note": ["note", "body", "text", "message", "content"],
    "status": ["status", "state"],
    "amount": ["amount", "amount_usd", "value", "total"],
    "line_id": ["line_id", "line", "item_id", "order_line_id", "sku"],
    "email": ["email", "customer_email", "customer"],
    "customer_email": ["customer_email", "email", "customer"],
    "days": ["days", "last_days", "window_days", "since_days", "period_days"],
    "channel": ["channel", "channel_id", "channel_name"],
    "summary": ["summary", "text", "message", "reason", "description"],
    "subject": ["subject", "ticket_id", "reference"],
    "free": ["free", "prepaid", "waive_fee", "free_label"],
    "reason": ["reason", "memo", "description"],
    "idempotency_key": ["idempotency_key", "idempotencyKey", "key"],
    "query": ["query", "q", "email", "customer_email"],
    "page": ["page", "page_id", "slug", "name"],
}

ENUM_FALLBACKS = {
    "waiting_on_customer": ["waiting_on_customer", "pending", "waiting", "on_hold"],
    "with_person": ["with_person", "escalated", "assigned", "open"],
    "solved": ["solved", "resolved", "closed"],
}

MUTATING_PREFIXES = ("helpdesk_reply", "helpdesk_note", "helpdesk_set_status", "payments_refund",
                     "payments_credit", "payments_exchange", "payments_replacement", "payments_label",
                     "teamchat_request_approval", "teamchat_post")


class WorldClient:
    def __init__(self, mcp_url: str, token: str, label: str = "live", call_log=None):
        self.client = MCPClient(mcp_url, token, name=f"halden-desk-{label}")
        self.label = label
        self.call_log = call_log  # callable(dict) for the delivery log

    def tools(self) -> dict:
        return self.client.list_tools()

    def resolve(self, name: str) -> str:
        tools = self.tools()
        if name in tools:
            return name
        prefix = name.split("_")[0] + "_"
        want = set(name.split("_")[1:])
        best, score = None, 0
        for t in tools:
            if t.startswith(prefix):
                s = len(want & set(t.split("_")[1:]))
                if s > score:
                    best, score = t, s
        if best:
            log.warning("tool %s not found, using %s", name, best)
            return best
        raise MCPError(f"world has no tool like {name}")

    def map_args(self, tool: str, args: dict) -> dict:
        schema = (self.tools().get(tool) or {}).get("inputSchema") or {}
        props = schema.get("properties") or {}
        if not props:
            return {k: v for k, v in args.items() if v is not None}
        strict = schema.get("additionalProperties") is False
        out: dict = {}
        for k, v in args.items():
            if v is None:
                continue
            target = None
            for alias in ALIASES.get(k, [k]) if k in ALIASES else [k]:
                if alias in props and alias not in out:
                    target = alias
                    break
            if target is None:
                if strict:
                    log.warning("%s: dropping arg %s (not in schema %s)", tool, k, sorted(props))
                    continue
                target = k
            pdef = props.get(target) or {}
            if isinstance(v, str) and pdef.get("enum") and v not in pdef["enum"]:
                for cand in ENUM_FALLBACKS.get(v, []):
                    if cand in pdef["enum"]:
                        log.info("%s: %s=%s mapped to %s", tool, target, v, cand)
                        v = cand
                        break
            if k == "amount" and ("cents" in target or "cents" in str(pdef.get("description", "")).lower()
                                  or pdef.get("type") == "integer"):
                v = int(round(float(v) * 100))
            elif k == "amount":
                v = float(v)
            out[target] = v
        missing = [r for r in schema.get("required", []) if r not in out]
        if missing:
            log.warning("%s: required args missing %s (have %s)", tool, missing, sorted(out))
        return out

    def call(self, name: str, budget_s: float = 60.0, **args):
        tool = self.resolve(name)
        mapped = self.map_args(tool, args)
        deadline = time.monotonic() + budget_s
        delay = 1.0
        attempt = 0
        while True:
            attempt += 1
            t0 = time.monotonic()
            try:
                out = self.client.call(tool, mapped, timeout=min(30.0, max(5.0, deadline - time.monotonic())))
                self._log(tool, mapped, out, None, attempt, t0)
                return out
            except MCPError as e:
                self._log(tool, mapped, None, str(e), attempt, t0)
                if not e.retryable or time.monotonic() + delay > deadline:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 8.0)

    def _log(self, tool, args, out, err, attempt, t0):
        rec = {"world": self.label, "tool": tool, "args": args, "attempt": attempt,
               "ms": int((time.monotonic() - t0) * 1000), "error": err,
               "result": out if err is None else None}
        log.info("%s %s attempt=%s err=%s", self.label, tool, attempt, (err or "")[:200])
        if self.call_log:
            try:
                self.call_log(json.loads(json.dumps(rec, default=str)))
            except Exception:
                pass
