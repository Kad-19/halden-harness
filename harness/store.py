"""Durable state for the harness and its apps: one SQLite file.

* kv(ns, key) -> JSON: delivered request ids, handled tickets, approvals, webhook ids, orders.
* ledger: one row per stage run (product, stage, harness, model, tokens, cost, time, outcome, commit).
* deliveries: one row per deliver call (request id, version that served it, status, latency).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS kv (ns TEXT, k TEXT, v TEXT, at REAL, PRIMARY KEY (ns, k));
            CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY, product TEXT, stage TEXT, harness TEXT,
                model TEXT, tokens_in INTEGER, tokens_out INTEGER, cost_usd REAL, started REAL, ended REAL,
                outcome TEXT, commit_sha TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS deliveries (request_id TEXT PRIMARY KEY, product TEXT, kind TEXT,
                version TEXT, status TEXT, summary TEXT, virtual_now TEXT, received REAL, answered REAL);
            CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, at REAL, rec TEXT);
            """)

    def get(self, ns: str, k: str):
        with self.lock:
            row = self.db.execute("SELECT v FROM kv WHERE ns=? AND k=?", (ns, str(k))).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, ns: str, k: str, v) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?,?)",
                            (ns, str(k), json.dumps(v, default=str), time.time()))

    def put_if_absent(self, ns: str, k: str, v) -> bool:
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO kv VALUES (?,?,?,?)",
                                  (ns, str(k), json.dumps(v, default=str), time.time()))
            return cur.rowcount == 1

    def all(self, ns: str) -> dict:
        with self.lock:
            rows = self.db.execute("SELECT k, v FROM kv WHERE ns=?", (ns,)).fetchall()
        return {k: json.loads(v) for k, v in rows}

    def log_call(self, rec: dict) -> None:
        with self.lock:
            self.db.execute("INSERT INTO calls (at, rec) VALUES (?,?)", (time.time(), json.dumps(rec, default=str)))

    def delivery(self, **row) -> None:
        cols = ["request_id", "product", "kind", "version", "status", "summary", "virtual_now", "received", "answered"]
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO deliveries VALUES ({','.join('?' * len(cols))})",
                            [row.get(c) for c in cols])


class Ledger:
    def __init__(self, store: Store, product: str, commit_sha: str | None = None):
        self.store = store
        self.product = product
        self.commit_sha = commit_sha

    def stage(self, stage: str, harness: str, model: str | None, started: float, outcome: str,
              tokens_in=None, tokens_out=None, cost_usd=0.0, detail: dict | None = None):
        with self.store.lock:
            self.store.db.execute(
                "INSERT INTO ledger (product, stage, harness, model, tokens_in, tokens_out, cost_usd, started, "
                "ended, outcome, commit_sha, detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.product, stage, harness, model, tokens_in, tokens_out, cost_usd, started, time.time(),
                 outcome, self.commit_sha, json.dumps(detail or {}, default=str)))

    def model_call(self, ticket_id: str, meta: dict):
        self.stage("serve.extract", "returns-desk", meta.get("model"), time.time() - (meta.get("ms") or 0) / 1000,
                   meta.get("reader", "?"), meta.get("tokens_in"), meta.get("tokens_out"), 0.0,
                   {"ticket_id": ticket_id, "provider": meta.get("provider")})
