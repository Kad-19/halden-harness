"""Call a world tool on the practice copy with the order's factory token (builder exploration).

  python tools/practice.py ORDER_ID TOOL '{"arg": "value"}'
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.mcp_http import MCPClient  # noqa: E402
from harness.store import Store  # noqa: E402

data = os.environ.get("HARNESS_DATA", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
st = Store(os.path.join(data, "harness.sqlite"))
order = st.get("product", sys.argv[1])["order"]
w = order["world"]
c = MCPClient(w["mcp_url"], w["factory_token"], name="kad19-builder")
print(json.dumps(c.call(sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}), indent=1, default=str))
