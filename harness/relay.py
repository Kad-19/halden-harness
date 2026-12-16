"""Relay transport: the harness connects out to Sim Hours and needs no public address.

Loop per worker: endpoint_inbox_next (wait up to 20 s) -> endpoint_inbox_ack -> handle the item by
kind (call, health, webhook, probe) -> endpoint_reply with output or error. At most 4 polls may
wait at once, so 3 workers poll. Every raw item is logged (tokens masked) to data/relay-items.jsonl
so a first contract check shows the exact shapes.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

from app.mcp_http import MCPClient, MCPError
from harness.frontdoor import Harness

log = logging.getLogger("relay")
SECRET_KEYS = re.compile(r"(token|secret|key|authorization)", re.I)


def mask(obj):
    if isinstance(obj, dict):
        return {k: ("***" if SECRET_KEYS.search(k) and isinstance(v, str) else mask(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    return obj


def _first(d: dict, *names):
    for n in names:
        if isinstance(d, dict) and d.get(n) is not None:
            return d[n]
    return None


def _maybe_json(x):
    if isinstance(x, str):
        try:
            return json.loads(x)
        except json.JSONDecodeError:
            return x
    return x


class Relay:
    def __init__(self, harness: Harness, url: str, key: str, workers: int = 3):
        self.h = harness
        self.url = url
        self.key = key
        self.workers = workers
        self.client = MCPClient(url, key, name="halden-relay", timeout=40)
        self.log_path = os.path.join(harness.data_dir, "relay-items.jsonl")
        self.log_lock = threading.Lock()
        self.stop = threading.Event()

    def _log(self, rec: dict):
        rec = dict(rec, at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        with self.log_lock, open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(mask(rec), default=str)[:20000] + "\n")

    def start(self):
        tools = self.client.list_tools()
        with open(os.path.join(self.h.data_dir, "relay-tools.json"), "w", encoding="utf-8") as fh:
            json.dump(tools, fh, indent=2)
        log.info("relay connected: %s tools: %s", self.url, ", ".join(sorted(tools)))
        threads = [threading.Thread(target=self._worker, args=(i,), daemon=True) for i in range(self.workers)]
        for t in threads:
            t.start()
        return threads

    # ------------------------------------------------------------------------------------
    def _worker(self, n: int):
        backoff = 1.0
        while not self.stop.is_set():
            try:
                res = self.client.call("endpoint_inbox_next", {"wait_s": 20}, timeout=40)
                backoff = 1.0
            except MCPError as e:
                log.warning("worker %s: inbox_next failed: %s", n, str(e)[:300])
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)
                continue
            item = res
            if isinstance(res, dict) and isinstance(res.get("item"), dict):
                item = res["item"]
            if not isinstance(item, dict) or not _first(item, "message_id", "id"):
                continue  # nothing waiting
            self._handle(item)

    def _handle(self, item: dict):
        mid = str(_first(item, "message_id", "id"))
        kind = str(_first(item, "kind", "type") or "")
        self._log({"dir": "in", "item": item})
        try:
            self.client.call("endpoint_inbox_ack", {"message_id": mid}, timeout=20)
        except MCPError as e:
            log.warning("ack %s failed (another worker may hold it): %s", mid, e)
            return
        output, error = None, None
        try:
            output = self.dispatch(kind, item)
        except Exception as e:
            log.exception("item %s (%s) failed", mid, kind)
            error = str(e)[:1000]
        reply = {"message_id": mid}
        if error is not None:
            reply["error"] = {"code": "internal_error", "message": error[:500]}
        else:
            reply["output"] = output
        for attempt in range(3):
            try:
                self.client.call("endpoint_reply", reply, timeout=20)
                break
            except MCPError as e:
                log.warning("reply %s failed (attempt %s): %s", mid, attempt + 1, e)
                time.sleep(1 + attempt)
        self._log({"dir": "out", "message_id": mid, "kind": kind, "reply": reply})

    def dispatch(self, kind: str, item: dict):
        body = _maybe_json(_first(item, "payload", "body", "request", "data", "input")) or {}
        if kind == "probe":
            return {"status": 200, "body": {"ok": True, **self.h.describe()}}
        if kind == "health":
            return self.h.describe()
        if kind == "call":
            src = body if isinstance(body, dict) and _first(body, "tool", "name", "method") else item
            tool = _first(src, "tool", "name", "method", "tool_name")
            args = _maybe_json(_first(src, "arguments", "args", "input", "params")) or {}
            if tool == "tools/call" and isinstance(args, dict):     # a raw JSON-RPC body
                tool, args = args.get("name"), args.get("arguments") or {}
            return self.h.call_tool(str(tool), args if isinstance(args, dict) else {})
        if kind == "webhook":
            headers = _first(item, "headers") or (body.get("headers") if isinstance(body, dict) else None) or {}
            event = body
            if isinstance(body, dict) and "type" not in body:
                inner = _maybe_json(_first(body, "body", "event", "payload"))
                event = inner if isinstance(inner, dict) and "type" in inner else \
                    {"type": item.get("type"), "data": body.get("data", body)}
            wid = _first(headers, "webhook-id", "Webhook-Id") or _first(item, "webhook_id") or \
                (event.get("id") if isinstance(event, dict) else None)
            return self.h.webhook(event if isinstance(event, dict) else {}, wid)
        raise ValueError(f"unknown item kind {kind!r}")
