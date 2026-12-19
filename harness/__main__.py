"""Command line.

  python -m harness relay     run the harness over the Sim Hours relay (needs SIMHOURS_RELAY_KEY)
  python -m harness checks    run the examiner checks on policy v1 and the brief's change
  python -m harness status    print orders, deliveries and the ledger from data/harness.sqlite
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_dotenv(path: str):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main(argv: list[str]) -> int:
    load_dotenv(os.path.join(ROOT, ".env"))
    data_dir = os.environ.get("HARNESS_DATA", os.path.join(ROOT, "data"))
    os.makedirs(data_dir, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(os.path.join(data_dir, "harness.log"), encoding="utf-8")])
    cmd = argv[1] if len(argv) > 1 else "help"

    if cmd == "relay":
        from harness.frontdoor import Harness
        from harness.relay import Relay
        key = os.environ.get("SIMHOURS_RELAY_KEY")
        if not key:
            print("Set SIMHOURS_RELAY_KEY in .env (the swrelay.v1... key Sim Hours showed once).")
            return 2
        url = os.environ.get("SIMHOURS_RELAY_URL", "https://simhours.10academy.org/api/mcp/relay")
        h = Harness(data_dir)
        relay = Relay(h, url, key)
        for attempt in range(1, 1000):
            try:
                relay.start()
                break
            except Exception as e:   # the relay can be slow to answer; keep trying
                logging.getLogger("main").warning("relay connect attempt %s failed: %s", attempt, str(e)[:200])
                time.sleep(min(5 * attempt, 30))
        h.reprocess()
        print(f"Harness running over the relay ({url}). Leave this window open. Ctrl+C to stop.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    if cmd == "checks":
        import runpy
        sys.argv = ["run_checks"]
        try:
            runpy.run_module("checks.run_checks", run_name="__main__")
        except SystemExit as e:
            return int(e.code or 0)
        return 0

    if cmd == "status":
        from harness.store import Store
        s = Store(os.path.join(data_dir, "harness.sqlite"))
        print("ORDERS")
        for oid, o in s.all("order").items():
            print(" ", oid, o.get("kind"), o.get("state"), o.get("stage"), o.get("note") or "")
        print("DELIVERIES")
        for r in s.db.execute("SELECT request_id, version, status, substr(summary,1,110) FROM deliveries "
                              "ORDER BY received"):
            print(" ", *r)
        print("LEDGER")
        for r in s.db.execute("SELECT stage, harness, model, tokens_in, tokens_out, round(ended-started,2), outcome "
                              "FROM ledger ORDER BY id"):
            print(" ", *r)
        return 0

    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
