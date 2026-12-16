"""Turn the services' answers into the shapes the engine reads.

The field names of the client's services are read at run time, so this module accepts the
common spellings and records anything it had to guess. Money is read as dollars unless the field
name says cents.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


def _unwrap(d, *keys):
    if not isinstance(d, dict):
        return d
    for k in keys:
        if isinstance(d.get(k), dict):
            return d[k]
    return d


def pick(d: dict, *names, default=None):
    if not isinstance(d, dict):
        return default
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
    return default


MINOR_UNITS = {"on": False}  # set by the desk from the payments tool schemas


def dollars(d: dict, *names) -> Decimal | None:
    for n in names:
        for key in (n, n + "_cents"):
            if isinstance(d, dict) and d.get(key) is not None:
                v = d[key]
                if isinstance(v, dict):
                    v = pick(v, "amount", "value")
                    if v is None:
                        continue
                val = Decimal(str(v))
                if key.endswith("_cents") or (MINOR_UNITS["on"] and isinstance(v, int) and not isinstance(v, bool)):
                    return val / 100
                return val
    return None


# --- US Eastern calendar date without tzdata (works the same on Windows) --------------------
def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def eastern_date(ts: str | None) -> date | None:
    """Calendar date in US Eastern for an ISO timestamp (or the date itself for a bare date)."""
    if not ts:
        return None
    s = str(ts).strip()
    if len(s) == 10:
        return date.fromisoformat(s)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.date()  # already local shop time
    utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    y = utc.year
    dst_start = datetime.combine(_nth_sunday(y, 3, 2), datetime.min.time()) + timedelta(hours=7)   # 2am EST
    dst_end = datetime.combine(_nth_sunday(y, 11, 1), datetime.min.time()) + timedelta(hours=6)    # 2am EDT
    offset = -4 if dst_start <= utc < dst_end else -5
    return (utc + timedelta(hours=offset)).date()


def norm_order(raw) -> dict | None:
    if not raw:
        return None
    o = _unwrap(raw, "order")
    lines_raw = pick(o, "lines", "items", "line_items", "order_lines", default=[]) or []
    if isinstance(lines_raw, dict):   # keyed by line id
        lines_raw = [dict(v, line_id=v.get("line_id", k)) if isinstance(v, dict) else v for k, v in lines_raw.items()]
    lines = []
    for i, ln in enumerate(lines_raw):
        kit = pick(ln, "kit_parts", "parts", "kit", "components", default=[]) or []
        parts = []
        for p in kit if isinstance(kit, list) else []:
            lp = dollars(p, "list_price", "price", "list")
            parts.append({"name": pick(p, "name", "title", "sku", default=""), "list_price": lp or Decimal("0")})
        lines.append({
            "line_id": pick(ln, "line_id", "id", "sku", default=f"line-{i + 1}"),
            "name": pick(ln, "name", "title", "product_name", "description", "sku", default="item"),
            "sku": pick(ln, "sku", "product_id", "item_id"),
            "price_paid": dollars(ln, "price_paid", "paid", "amount_paid", "price", "unit_price"),
            "list_price": dollars(ln, "list_price"),
            "final_sale": bool(pick(ln, "final_sale", "is_final_sale", default=False)),
            "refunded": (dollars(ln, "refunded", "amount_refunded", "already_refunded", "refunded_amount") or Decimal("0"))
                        + (dollars(ln, "credited") or Decimal("0")),
            "kit_parts": parts,
            "quantity": pick(ln, "quantity", "qty", default=1),
        })
    if not lines and dollars(o, "paid", "total_paid", "amount_paid", "total") is not None:
        # An order without lines: treat the whole order as one line.
        lines.append({"line_id": None, "name": pick(o, "item", "product", "name", default="order"), "sku": None,
                      "price_paid": dollars(o, "paid", "total_paid", "amount_paid", "total"),
                      "final_sale": bool(pick(o, "final_sale", default=False)),
                      "refunded": (dollars(o, "refunded") or Decimal("0")) + (dollars(o, "credited") or Decimal("0")),
                      "kit_parts": [], "quantity": 1})
    delivered = pick(o, "delivered_at", "delivery_date", "delivered_on", "delivered")
    return {
        "order_id": pick(o, "order_id", "id", "number"),
        "customer_email": (pick(o, "customer_email", "email") or "").strip().lower() or None,
        "customer_id": pick(o, "customer_id", "customer") if isinstance(pick(o, "customer_id", "customer"), str) else None,
        "gift": bool(pick(o, "gift", "is_gift", "gift_flag", default=False)),
        "delivered": eastern_date(delivered) if delivered else None,
        "shipping_fee": dollars(o, "shipping_fee", "shipping", "shipping_paid") or Decimal("0"),
        "open_dispute": bool(pick(o, "open_dispute", "dispute_open", "has_open_dispute", "dispute", default=False)),
        "lines": lines,
        "raw_keys": sorted(o.keys()) if isinstance(o, dict) else [],
    }


def norm_ticket(raw) -> dict:
    t = _unwrap(raw, "ticket")
    text = pick(t, "body", "description", "text", "message", "content", default="")
    msgs = pick(t, "messages", "comments", "thread")
    if not text and isinstance(msgs, list):
        text = "\n".join(str(pick(m, "body", "text", "content", default="")) for m in msgs if isinstance(m, dict))
    requester = pick(t, "requester", "customer", "from")
    email = pick(t, "customer_email", "requester_email", "email", "from_email")
    if not email and isinstance(requester, dict):
        email = pick(requester, "email")
    elif not email and isinstance(requester, str) and "@" in requester:
        email = requester
    return {
        "ticket_id": pick(t, "ticket_id", "id"),
        "subject": pick(t, "subject", "title", default=""),
        "text": str(text or ""),
        "email": (email or "").strip().lower() or None,
        "customer_id": (pick(t, "customer_id", "customer") if isinstance(pick(t, "customer_id", "customer"), str)
                        else (pick(requester, "id") if isinstance(requester, dict) else None)),
        "order_id": pick(t, "order_id", "order_number", "order"),
        "created_at": pick(t, "created_at", "opened_at", "created", "timestamp"),
        "status": pick(t, "status", "state"),
    }


def count_returns(raw) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        return len(raw)
    if isinstance(raw, dict):
        for k in ("count", "total", "returns_count", "n"):
            if isinstance(raw.get(k), int):
                return raw[k]
        for k in ("returns", "items", "results"):
            if isinstance(raw.get(k), list):
                return len(raw[k])
    return None


def first_order_id(raw) -> str | None:
    if isinstance(raw, dict):
        for k in ("orders", "results", "items"):
            if isinstance(raw.get(k), list):
                raw = raw[k]
                break
        else:
            return pick(raw, "order_id", "id")
    if isinstance(raw, list) and raw:
        x = raw[0]
        return pick(x, "order_id", "id") if isinstance(x, dict) else str(x)
    return None
