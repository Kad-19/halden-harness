"""Ask one more question during the build (builder follow-up), logged like the harness's own asks.

  python tools/ask.py ORDER_ID PERSONA KEY "question" "why"
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.mcp_http import MCPClient  # noqa: E402
from harness import newclient  # noqa: E402
from harness.store import Ledger, Store  # noqa: E402

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
data = os.environ.get("HARNESS_DATA", os.path.join(root, "data"))
st = Store(os.path.join(data, "harness.sqlite"))
oid, persona, key, q = sys.argv[1:5]
why = sys.argv[5] if len(sys.argv) > 5 else None
order = st.get("product", oid)["order"]
w = order["world"]
c = MCPClient(w["mcp_url"], w["factory_token"], name="kad19-factory")
ans = newclient.ask(c, st, oid, [{"persona": persona, "key": key, "question": q, "why": why}],
                    Ledger(st, oid), os.path.join(data, "products", oid, "discovery", "conversation.jsonl"))
print(ans[-1]["answer"])
