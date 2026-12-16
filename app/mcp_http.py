"""A small MCP client over Streamable HTTP, written with the Python standard library only.

It speaks JSON-RPC 2.0: initialize, tools/list and tools/call, and reads either a JSON body or a
text/event-stream body. It is used for the world's services, the Sim Hours relay and the
factory tools (view, ask_person, mark_build_complete, report_change_live).
"""
from __future__ import annotations

import itertools
import json
import ssl
import threading
import urllib.error
import urllib.request

PROTOCOL_VERSION = "2025-06-18"


class MCPError(Exception):
    def __init__(self, message: str, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class ToolError(MCPError):
    """The tool answered with isError: true."""


def _ssl_context():
    try:
        import certifi  # optional
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class MCPClient:
    def __init__(self, url: str, token: str | None, name: str = "halden-harness", timeout: float = 60.0):
        self.url = url
        self.token = token
        self.name = name
        self.timeout = timeout
        self.session_id: str | None = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._initialized = False
        self._ctx = _ssl_context()
        self._tools: dict | None = None

    # -- transport -------------------------------------------------------------------------
    def _post(self, payload: dict, timeout: float | None = None):
        body = json.dumps(payload).encode()
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
            "User-Agent": "halden-harness/1",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self._ctx) as resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self.session_id = sid
                ctype = resp.headers.get("Content-Type", "")
                raw = resp.read().decode("utf-8", "replace")
                return ctype, raw
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:2000]
            retry = e.code in (408, 425, 429, 500, 502, 503, 504)
            if e.code == 404 and self.session_id:
                self.session_id = None
                self._initialized = False
                retry = True
            raise MCPError(f"HTTP {e.code} from {self.url}: {text}", status=e.code, retryable=retry) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            raise MCPError(f"network error calling {self.url}: {e}", retryable=True) from None

    @staticmethod
    def _parse(ctype: str, raw: str, want_id):
        if not raw.strip():
            return None
        msgs = []
        if "text/event-stream" in ctype:
            data_lines: list[str] = []
            for line in raw.splitlines() + [""]:
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
                elif line == "" and data_lines:
                    try:
                        msgs.append(json.loads("\n".join(data_lines)))
                    except json.JSONDecodeError:
                        pass
                    data_lines = []
        else:
            parsed = json.loads(raw)
            msgs = parsed if isinstance(parsed, list) else [parsed]
        for m in msgs:
            if isinstance(m, dict) and m.get("id") == want_id:
                return m
        return msgs[-1] if msgs else None

    def _rpc(self, method: str, params: dict | None = None, timeout: float | None = None):
        rid = next(self._ids)
        payload = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            payload["params"] = params
        ctype, raw = self._post(payload, timeout)
        msg = self._parse(ctype, raw, rid)
        if msg is None:
            raise MCPError(f"empty answer to {method}", retryable=True)
        if "error" in msg:
            err = msg["error"]
            raise MCPError(f"{method} failed: {err.get('code')} {err.get('message')}")
        return msg.get("result")

    def initialize(self):
        with self._lock:
            if self._initialized:
                return
            self._rpc("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": self.name, "version": "1.0.0"},
            })
            try:
                self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            except MCPError:
                pass
            self._initialized = True

    # -- tools -----------------------------------------------------------------------------
    def list_tools(self, refresh: bool = False) -> dict:
        if self._tools is not None and not refresh:
            return self._tools
        self.initialize()
        tools, cursor = {}, None
        while True:
            res = self._rpc("tools/list", {"cursor": cursor} if cursor else {}) or {}
            for t in res.get("tools", []):
                tools[t["name"]] = t
            cursor = res.get("nextCursor")
            if not cursor:
                break
        self._tools = tools
        return tools

    def call(self, name: str, arguments: dict | None = None, timeout: float | None = None):
        self.initialize()
        res = self._rpc("tools/call", {"name": name, "arguments": arguments or {}}, timeout) or {}
        out = res.get("structuredContent")
        texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
        if out is None and texts:
            joined = "\n".join(texts)
            try:
                out = json.loads(joined)
            except json.JSONDecodeError:
                out = {"text": joined}
        if res.get("isError"):
            msg = json.dumps(out)[:1500] if out is not None else "tool error"
            low = msg.lower()
            retry = any(k in low for k in ("503", "unavailable", "timeout", "temporar", "try again", "429"))
            raise ToolError(f"{name}: {msg}", retryable=retry)
        if isinstance(out, dict) and set(out.keys()) == {"result"}:
            out = out["result"]
        # Sim Hours wraps answers as {"ok", "data", "error", "grade"}.
        if isinstance(out, dict) and "ok" in out and ("data" in out or "error" in out):
            if out.get("ok") is False:
                err = out.get("error") or {}
                text = json.dumps(err)[:1500]
                low = text.lower()
                retry = any(k in low for k in ("503", "unavailable", "timeout", "temporar", "try again", "429", "brownout"))
                raise ToolError(f"{name}: {text}", retryable=retry)
            out = out.get("data")
        # Service answers inside: {"status": "ok", "replayed": bool, "response": {...}, "tool": ...}
        if isinstance(out, dict) and "response" in out and "status" in out and ("tool" in out or "replayed" in out):
            if str(out.get("status")).lower() not in ("ok", "success", "succeeded"):
                text = json.dumps(out)[:1500]
                low = text.lower()
                retry = any(k in low for k in ("503", "unavailable", "timeout", "temporar", "try again", "429", "brownout"))
                raise ToolError(f"{name}: {text}", retryable=retry)
            out = out.get("response")
        return out
