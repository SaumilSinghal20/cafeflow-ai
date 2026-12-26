"""AI Data Assistant — owner asks in plain English/Hinglish, system answers
from live cafe data through a SAFE, allowlisted query layer.

How safety works (the interview answer):
- The question is classified into ONE allowlisted intent + sanitised params
  (date range, limit, phone). Classification is rule-based by default; if
  GROQ_API_KEY is set, Groq may classify instead — but it can only pick
  from the same allowlist, and its params are re-validated/clamped here.
- Neither the owner nor the model can supply SQL. Every intent maps to a
  fixed, parameterised query written in this file. Read-only: mutation
  requests are refused, nothing here writes except an audit log row.
- Phone numbers are masked to last 4 digits, except when the owner
  explicitly looks up one customer by phone. Managers are read-only and
  always see masked phones.
"""
import hashlib
import json
import re
import threading
import time
from datetime import date, timedelta

import ai_providers
import core

MAX_LIMIT = 100
DEFAULT_LIMIT = 20

# intent -> one-line description (also shown to Groq + in help answer)
INTENTS = {
    "overview": "today's headline numbers: sales, orders, bookings, tokens",
    "sales_summary": "sales/revenue totals for a date range",
    "transactions": "individual payment transactions (entries) in a range",
    "token_payments": "booking token payments and their status",
    "refunds_credits": "refunds and booking-token credits adjusted in bills",
    "bookings": "reservations/bookings in a range or recent bookings",
    "no_shows_late": "no-shows and late guests / table reallocations",
    "top_items": "best-selling menu items by quantity and revenue",
    "repeat_customers": "repeat vs new customers, top regulars",
    "inactive_customers": "customers who have not visited in N days",
    "coupon_redemptions": "coupon/offer redemptions",
    "kitchen_orders": "kitchen order queue and status counts",
    "staff_actions": "staff audit: check-ins, late-guest allotments, cash marked",
    "feedback": "ratings and recent feedback",
    "customer_lookup": "one customer by exact phone number (owner only unmasked)",
    "help": "what the assistant can answer",
    # Legacy aliases (same fixed queries, kept for existing UI/tests)
    "recent_reservations": "most recent reservations",
    "top_offer_redemptions": "top offers by redemptions",
    "repeat_vs_new": "repeat vs new customers this month",
}

MUTATION_WORDS = (
    "delete", "update", "insert", "drop table", "truncate", "alter table",
    "remove all", "cancel all", "refund karo", "delete karo", "hata do",
    "change the price", "set price",
)


class AssistantError(ValueError):
    pass


_CACHE = {}
_CACHE_LOCK = threading.Lock()
CACHE_TTL_SECONDS = 20
CACHEABLE_INTENTS = {"overview", "sales_summary", "top_items",
                     "coupon_redemptions", "top_offer_redemptions",
                     "kitchen_orders", "feedback", "repeat_customers",
                     "repeat_vs_new"}


def ensure_assistant_schema(conn):
    # Indexes for the assistant's fixed queries (idempotent, cheap).
    for ddl in (
        "CREATE INDEX IF NOT EXISTS idx_ai_orders_placed ON orders(placed_at)",
        "CREATE INDEX IF NOT EXISTS idx_ai_payments_paid ON payments(paid_at)",
        "CREATE INDEX IF NOT EXISTS idx_ai_res_date ON reservations(date)",
        "CREATE INDEX IF NOT EXISTS idx_ai_redemptions_at ON redemptions(redeemed_at)",
        "CREATE INDEX IF NOT EXISTS idx_ai_order_items_order ON order_items(order_id)",
    ):
        table = ddl.split(" ON ")[1].split("(")[0]
        if _table_exists(conn, table):
            conn.execute(ddl)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ai_query_log (
            id INTEGER PRIMARY KEY,
            staff_username TEXT, role TEXT, question TEXT NOT NULL,
            intent TEXT NOT NULL, provider TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
    conn.commit()


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone() is not None


def mask_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) <= 4:
        return "••••" if digits else phone
    return "••••••" + digits[-4:]


def _mask_rows(rows, unmask=False):
    if unmask:
        return rows
    out = []
    for r in rows:
        d = dict(r)
        for k, v in d.items():
            if "phone" in k and v:
                d[k] = mask_phone(v)
        out.append(d)
    return out


def _rupees(paise):
    return "₹" + f"{(paise or 0) / 100:,.0f}"


# ------------------------------------------------------------ date parsing
def _parse_range(text, today=None):
    """Return (start_date, end_date, label). Defaults to today."""
    today = today or core.today()
    low = text.lower()
    iso = re.findall(r"(\d{4})-(\d{2})-(\d{2})", low)
    if len(iso) >= 2:
        a, b = date(*map(int, iso[0])), date(*map(int, iso[1]))
        return (min(a, b), max(a, b), f"{min(a,b)} to {max(a,b)}")
    if len(iso) == 1:
        d = date(*map(int, iso[0]))
        return d, d, str(d)
    m = re.search(r"(?:last|pichle|past)\s+(\d{1,3})\s*(?:days?|din)", low)
    if m:
        n = min(int(m.group(1)), 365)
        return today - timedelta(days=n - 1), today, f"last {n} days"
    if any(w in low for w in ("yesterday", "kal ka", "kal ki", "kal ke")):
        d = today - timedelta(days=1)
        return d, d, "yesterday"
    if any(w in low for w in ("this week", "is hafte", "is week")):
        start = today - timedelta(days=today.weekday())
        return start, today, "this week"
    if any(w in low for w in ("last week", "pichle hafte", "pichla hafta")):
        end = today - timedelta(days=today.weekday() + 1)
        return end - timedelta(days=6), end, "last week"
    if any(w in low for w in ("this month", "is mahine", "is month")):
        return today.replace(day=1), today, "this month"
    if any(w in low for w in ("last month", "pichle mahine", "pichla mahina")):
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end, "last month"
    if any(w in low for w in ("all time", "total ab tak", "ab tak", "overall",
                              "sab kuch", "everything")):
        return date(2000, 1, 1), today, "all time"
    return today, today, "today"


def _parse_limit(text, default=DEFAULT_LIMIT):
    m = re.search(r"(?:recent|last|top|latest|pehle|first)\s+(\d{1,3})", text.lower())
    if m:
        return max(1, min(int(m.group(1)), MAX_LIMIT))
    return default


def _parse_phone(text):
    m = re.search(r"(?:\+?91[\s-]?)?([6-9]\d{9})\b", text)
    return m.group(1) if m else None


# -------------------------------------------------------- rule classifier
def classify_rules(query):
    """English + Hinglish keyword intent classification. Returns
    (intent, params). Params are already sanitised."""
    text = (query or "").strip()
    low = text.lower()
    if not low:
        raise AssistantError(
            "Type a question, e.g. 'aaj ki sales kitni hui?' or "
            "'show today's transactions'.")
    start, end, label = _parse_range(text)
    params = {"start": start.isoformat(), "end": end.isoformat(),
              "range_label": label, "limit": _parse_limit(text), "offset": 0}

    if any(w in low for w in MUTATION_WORDS) or re.search(
            r"\b(delete|update|insert|drop|truncate)\b.*\b(from|table|set)\b", low):
        return "mutation_blocked", params

    phone = _parse_phone(text)
    if phone and any(w in low for w in (
            "customer", "phone", "number", "lookup", "kaun", "details",
            "history", "profile")):
        params["phone"] = phone
        return "customer_lookup", params

    def has(*words):
        return any(w in low for w in words)

    if has("no-show", "no show", "noshow", "late guest", "late aaye",
           "late aya", "late aaya", "reallocat", "table change"):
        return "no_shows_late", params
    if has("refund", "credit adjust", "token adjust", "bill me adjust",
           "bill mein adjust", "credits"):
        return "refunds_credits", params
    if has("token payment", "token paid", "token kitna", "token amount",
           "booking token", "advance payment"):
        return "token_payments", params
    if has("transaction", "entries", "entry", "ledger", "payment list",
           "payments dikhao", "saare payment", "all payments", "upi",
           "cash collection", "cash kitna"):
        return "transactions", params
    if has("top item", "best selling", "bestseller", "sabse zyada bika",
           "sabse zyada bik", "popular item", "top selling", "item sales"):
        return "top_items", params
    if has("kitchen", "order queue", "orders pending", "pending orders",
           "kitne order", "order status"):
        return "kitchen_orders", params
    if has("staff", "audit", "kisne", "who checked", "check-in kisne",
           "cashier ne", "marked by"):
        return "staff_actions", params
    if has("coupon", "redemption", "offer use", "code use", "discount kitna"):
        if "top offer" in low:
            return "top_offer_redemptions", params
        return "coupon_redemptions", params
    if has("inactive", "not visited", "nahi aaye", "nahi aya", "haven't come",
           "hasn't come", "win back", "wapas nahi"):
        m = re.search(r"(\d{1,3})\s*(?:days?|din)", low)
        params["days"] = min(int(m.group(1)), 730) if m else 45
        return "inactive_customers", params
    if has("repeat", "regular customer", "loyal", "new customer",
           "naye customer", "top customer"):
        if "repeat vs new" in low:
            return "repeat_vs_new", params
        return "repeat_customers", params
    if has("feedback", "rating", "review"):
        return "feedback", params
    if has("reservation", "booking", "table book", "bookings"):
        if has("recent", "latest", "last") and not has(
                "today", "aaj", "yesterday", "kal", "week", "month", "mahine"):
            params["range_label"] = "recent"
            return "recent_reservations", params
        return "bookings", params
    if has("sales", "revenue", "kamai", "bikri", "kitna kamaya",
           "kitni sale", "earning", "income", "collection"):
        return "sales_summary", params
    if has("overview", "summary", "aaj ka haal", "dashboard", "sab batao",
           "all data", "poora data", "report"):
        return "overview", params
    if phone:
        params["phone"] = phone
        return "customer_lookup", params
    return "help", params


def _sanitise_params(raw, fallback):
    """Validate Groq-supplied params against the same rules as rule params."""
    params = dict(fallback)
    if not isinstance(raw, dict):
        return params
    for key in ("start", "end"):
        val = raw.get(key)
        if isinstance(val, str):
            try:
                params[key] = date.fromisoformat(val).isoformat()
            except ValueError:
                pass
    if params["end"] < params["start"]:
        params["start"], params["end"] = params["end"], params["start"]
    if raw.get("range_label") and isinstance(raw["range_label"], str):
        params["range_label"] = raw["range_label"][:60]
    try:
        params["limit"] = max(1, min(int(raw.get("limit", params["limit"])),
                                     MAX_LIMIT))
    except (TypeError, ValueError):
        pass
    try:
        params["days"] = max(1, min(int(raw.get("days", 45)), 730))
    except (TypeError, ValueError):
        pass
    phone = _parse_phone(str(raw.get("phone") or ""))
    if phone:
        params["phone"] = phone
    return params


def classify_groq(query, settings):
    """Groq picks an allowlisted intent only. Raises ProviderError on any
    problem; caller falls back to rules. Model output is never trusted
    beyond the allowlist + sanitised params."""
    intent_list = "\n".join(f"- {k}: {v}" for k, v in INTENTS.items())
    system = (
        "You classify a cafe owner's data question (English or Hinglish) "
        "into exactly one intent from this allowlist:\n" + intent_list +
        "\nReply with JSON only: {\"intent\": \"<one allowlisted intent>\", "
        "\"start\": \"YYYY-MM-DD or null\", \"end\": \"YYYY-MM-DD or null\", "
        "\"range_label\": \"short label\", \"limit\": 20, \"days\": 45, "
        "\"phone\": \"10-digit or null\"}. "
        f"Today is {core.today().isoformat()} (Asia/Kolkata). "
        "Never output SQL. If the owner asks to delete/update/change data, "
        "use intent \"help\". If unsure, use \"help\".")
    parsed = ai_providers.groq_chat_json(settings, system, query[:500])
    intent = parsed.get("intent")
    if intent not in INTENTS:
        raise ai_providers.ProviderError("Groq picked a non-allowlisted intent.")
    _, fallback = classify_rules(query)
    return intent, _sanitise_params(parsed, fallback)


# ------------------------------------------------------------- execution
def _page(rows, total, params):
    return {"total": total, "limit": params["limit"],
            "offset": params.get("offset", 0),
            "has_more": params.get("offset", 0) + len(rows) < total}


def _orders_ready(conn):
    return _table_exists(conn, "orders") and _table_exists(conn, "payments")


def execute(conn, intent, params, role="owner"):
    """Run the fixed query for an allowlisted intent. Read-only."""
    start, end, label = params["start"], params["end"], params["range_label"]
    limit, offset = params["limit"], params.get("offset", 0)
    unmask = role == "owner" and intent == "customer_lookup"
    base = {"intent": intent, "date_range": {"start": start, "end": end,
                                             "label": label}}

    if intent == "help":
        return {**base, "query_ran": "no query ran",
                "answer": "Ask me things like: 'aaj ki sales kitni hui?', "
                          "'show today's transactions', 'token payments this "
                          "week', 'refunds and credits', 'no-shows and late "
                          "guests', 'top selling items', 'repeat customers', "
                          "'coupon redemptions', 'kitchen orders', 'staff "
                          "actions', or a customer phone number to look them up.",
                "rows": [], "examples": [
                    "aaj ki sales kitni hui?",
                    "show today's transactions",
                    "token payments this week",
                    "refunds and credits last 7 days",
                    "no-shows and late guests",
                    "top selling items this month",
                    "repeat vs new customers this month",
                    "coupon redemptions",
                    "kitchen orders pending",
                    "staff actions today"]}

    if intent == "overview":
        rows = []
        if _orders_ready(conn):
            r = conn.execute(
                """SELECT COUNT(*) n,
                          COALESCE(SUM(CASE WHEN payment_status IN ('paid','captured')
                                            AND status!='cancelled'
                                            THEN total_paise END),0) paid,
                          COALESCE(SUM(CASE WHEN payment_status='pending'
                                            AND status!='cancelled'
                                            THEN total_paise END),0) pending
                   FROM orders WHERE date(placed_at) BETWEEN ? AND ?""",
                (start, end)).fetchone()
            rows.append({"metric": "orders", "value": r["n"]})
            rows.append({"metric": "paid_sales", "value": _rupees(r["paid"])})
            rows.append({"metric": "cash_pending", "value": _rupees(r["pending"])})
        b = conn.execute(
            """SELECT COUNT(*) n,
                      COALESCE(SUM(CASE WHEN token_status='paid'
                                        THEN token_amount_paise END),0) tokens
               FROM reservations WHERE date BETWEEN ? AND ?""",
            (start, end)).fetchone()
        rows.append({"metric": "bookings", "value": b["n"]})
        rows.append({"metric": "token_collected", "value": _rupees(b["tokens"])})
        return {**base, "query_ran": "fixed overview aggregates over orders + "
                                     "reservations for the date range",
                "answer": f"Overview for {label}: " + ", ".join(
                    f"{r['metric'].replace('_', ' ')} {r['value']}" for r in rows) + ".",
                "rows": rows}

    if intent in ("sales_summary", "transactions", "top_items",
                   "kitchen_orders") and not _orders_ready(conn):
        return {**base, "query_ran": "orders tables not initialised yet",
                "answer": "No table orders have been placed yet, so there is "
                          "nothing to show here.", "rows": []}

    if intent == "sales_summary":
        r = conn.execute(
            """SELECT COUNT(*) orders,
                      COALESCE(SUM(CASE WHEN payment_status IN ('paid','captured')
                                        THEN total_paise END),0) paid_paise,
                      COALESCE(SUM(CASE WHEN payment_status='pending'
                                        THEN total_paise END),0) pending_paise,
                      COALESCE(SUM(discount_paise),0) discount_paise,
                      COALESCE(SUM(booking_token_adjustment_paise),0) token_adj_paise,
                      COALESCE(SUM(gst_paise),0) gst_paise
               FROM orders WHERE date(placed_at) BETWEEN ? AND ?
                 AND status != 'cancelled'""", (start, end)).fetchone()
        rows = [dict(r)]
        rows[0].update({"paid_rupees": r["paid_paise"] / 100,
                        "pending_rupees": r["pending_paise"] / 100})
        avg = r["paid_paise"] / r["orders"] if r["orders"] else 0
        return {**base,
                "query_ran": "SELECT aggregates FROM orders WHERE date(placed_at) "
                             "in range AND status != 'cancelled' (fixed query)",
                "answer": f"Sales {label}: {_rupees(r['paid_paise'])} paid from "
                          f"{r['orders']} orders (avg {_rupees(avg)}), "
                          f"{_rupees(r['pending_paise'])} cash pending, "
                          f"{_rupees(r['discount_paise'])} coupon discount, "
                          f"{_rupees(r['token_adj_paise'])} token adjusted.",
                "rows": rows}

    if intent == "transactions":
        total = conn.execute(
            """SELECT COUNT(*) n FROM payments p JOIN orders o ON o.id=p.order_id
               WHERE date(COALESCE(p.paid_at, p.created_at)) BETWEEN ? AND ?""",
            (start, end)).fetchone()["n"]
        rows = [dict(r) for r in conn.execute(
            """SELECT p.id AS payment_id, p.order_id, t.label AS table_label,
                      c.name AS customer, c.phone, p.method, p.status,
                      p.amount_paise, p.amount_paise/100.0 AS amount_rupees,
                      p.marked_by, COALESCE(p.paid_at, p.created_at) AS at
               FROM payments p JOIN orders o ON o.id = p.order_id
               JOIN cafe_tables t ON t.id = o.table_id
               JOIN customers c ON c.id = o.customer_id
               WHERE date(COALESCE(p.paid_at, p.created_at)) BETWEEN ? AND ?
               ORDER BY p.id DESC LIMIT ? OFFSET ?""",
            (start, end, limit, offset)).fetchall()]
        paid = conn.execute(
            """SELECT COALESCE(SUM(amount_paise),0) s FROM payments
               WHERE status IN ('paid','captured')
                 AND date(COALESCE(paid_at, created_at)) BETWEEN ? AND ?""",
            (start, end)).fetchone()["s"]
        return {**base, **_page(rows, total, params),
                "query_ran": "SELECT payments JOIN orders/tables/customers "
                             "WHERE payment date in range (fixed query, "
                             "phones masked)",
                "answer": f"{total} transaction entries {label}; "
                          f"{_rupees(paid)} collected. Showing {len(rows)}.",
                "rows": _mask_rows(rows, unmask)}

    if intent == "token_payments":
        total = conn.execute(
            """SELECT COUNT(*) n FROM reservations
               WHERE token_amount_paise > 0 AND date BETWEEN ? AND ?""",
            (start, end)).fetchone()["n"]
        rows = [dict(r) for r in conn.execute(
            """SELECT confirmation_code AS booking, name, phone, date, time,
                      table_code, party_size, token_amount_paise,
                      token_amount_paise/100.0 AS token_rupees, token_status,
                      checkin_status, status
               FROM reservations
               WHERE token_amount_paise > 0 AND date BETWEEN ? AND ?
               ORDER BY date DESC, id DESC LIMIT ? OFFSET ?""",
            (start, end, limit, offset)).fetchall()]
        paid = conn.execute(
            """SELECT COALESCE(SUM(token_amount_paise),0) s FROM reservations
               WHERE token_status='paid' AND date BETWEEN ? AND ?""",
            (start, end)).fetchone()["s"]
        return {**base, **_page(rows, total, params),
                "query_ran": "SELECT reservations WHERE token_amount_paise > 0 "
                             "AND booking date in range (fixed query)",
                "answer": f"{total} token bookings {label}; "
                          f"{_rupees(paid)} token collected. Showing {len(rows)}.",
                "rows": _mask_rows(rows, unmask)}

    if intent == "refunds_credits":
        rows = []
        if _orders_ready(conn):
            rows += [dict(r) for r in conn.execute(
                """SELECT 'refund' AS kind, o.id AS order_id, t.label AS table_label,
                          c.phone, o.total_paise AS amount_paise,
                          o.placed_at AS at
                   FROM orders o JOIN cafe_tables t ON t.id=o.table_id
                   JOIN customers c ON c.id=o.customer_id
                   WHERE o.payment_status='refunded'
                     AND date(o.placed_at) BETWEEN ? AND ?
                   ORDER BY o.id DESC LIMIT ?""",
                (start, end, limit)).fetchall()]
            rows += [dict(r) for r in conn.execute(
                """SELECT 'token_credit_adjusted' AS kind, o.id AS order_id,
                          t.label AS table_label, c.phone,
                          o.booking_token_adjustment_paise AS amount_paise,
                          o.placed_at AS at
                   FROM orders o JOIN cafe_tables t ON t.id=o.table_id
                   JOIN customers c ON c.id=o.customer_id
                   WHERE o.booking_token_adjustment_paise > 0
                     AND date(o.placed_at) BETWEEN ? AND ?
                   ORDER BY o.id DESC LIMIT ?""",
                (start, end, limit)).fetchall()]
        refunded = sum(r["amount_paise"] for r in rows if r["kind"] == "refund")
        credited = sum(r["amount_paise"] for r in rows
                       if r["kind"] == "token_credit_adjusted")
        return {**base,
                "query_ran": "SELECT refunded orders + token-adjusted orders "
                             "in range (fixed query)",
                "answer": f"Refunds {label}: {_rupees(refunded)}; booking-token "
                          f"credit adjusted in bills: {_rupees(credited)}.",
                "rows": _mask_rows(rows[:limit], unmask)}

    if intent in ("bookings", "recent_reservations"):
        if label == "recent":
            rows = core.recent_reservations(conn, limit)
            total = conn.execute("SELECT COUNT(*) n FROM reservations").fetchone()["n"]
            answer = f"Here are the {len(rows)} most recent reservations."
            query = f"SELECT ... FROM reservations ORDER BY created_at DESC LIMIT {limit}"
        else:
            total = conn.execute(
                "SELECT COUNT(*) n FROM reservations WHERE date BETWEEN ? AND ?",
                (start, end)).fetchone()["n"]
            rows = [dict(r) for r in conn.execute(
                """SELECT confirmation_code AS booking, name, phone, date, time,
                          table_code, party_size, status, token_status,
                          checkin_status
                   FROM reservations WHERE date BETWEEN ? AND ?
                   ORDER BY date, time LIMIT ? OFFSET ?""",
                (start, end, limit, offset)).fetchall()]
            answer = f"{total} bookings {label}. Showing {len(rows)}."
            query = ("SELECT reservations WHERE booking date in range "
                     "(fixed query, phones masked)")
        return {**base, **_page(rows, total, params), "query_ran": query,
                "answer": answer, "rows": _mask_rows(rows, unmask)}

    if intent == "no_shows_late":
        rows = [dict(r) for r in conn.execute(
            """SELECT confirmation_code AS booking, name, phone, date, time,
                      table_code, status, late_minutes, waitlisted_at
               FROM reservations
               WHERE date BETWEEN ? AND ?
                 AND (status='no_show' OR late_minutes IS NOT NULL
                      OR waitlisted_at IS NOT NULL)
               ORDER BY date DESC, id DESC LIMIT ? OFFSET ?""",
            (start, end, limit, offset)).fetchall()]
        realloc = []
        if _table_exists(conn, "reservation_reallocations"):
            realloc = [dict(r) for r in conn.execute(
                """SELECT action, original_table_code, new_table_code,
                          staff_username, late_minutes, token_credit_paise,
                          created_at
                   FROM reservation_reallocations
                   WHERE date(created_at) BETWEEN ? AND ?
                   ORDER BY id DESC LIMIT ?""",
                (start, end, limit)).fetchall()]
        return {**base,
                "query_ran": "SELECT no-show/late/waitlisted reservations + "
                             "reallocation audit in range (fixed query)",
                "answer": f"{len(rows)} no-show/late bookings and "
                          f"{len(realloc)} late-guest allotments {label}.",
                "rows": _mask_rows(rows, unmask), "reallocations": realloc}

    if intent == "top_items":
        rows = [dict(r) for r in conn.execute(
            """SELECT oi.name_snapshot AS item, SUM(oi.qty) AS qty_sold,
                      SUM(oi.qty * oi.price_paise_snapshot) AS revenue_paise,
                      SUM(oi.qty * oi.price_paise_snapshot)/100.0 AS revenue_rupees
               FROM order_items oi JOIN orders o ON o.id = oi.order_id
               WHERE date(o.placed_at) BETWEEN ? AND ? AND o.status != 'cancelled'
               GROUP BY oi.name_snapshot
               ORDER BY qty_sold DESC, revenue_paise DESC LIMIT ?""",
            (start, end, limit)).fetchall()]
        top = rows[0]["item"] if rows else "nothing yet"
        return {**base,
                "query_ran": "SELECT order_items grouped by item in range "
                             "(fixed query)",
                "answer": f"Top seller {label}: {top}.",
                "rows": rows}

    if intent in ("repeat_customers", "repeat_vs_new"):
        data = core.repeat_vs_new_this_month(conn)
        rows = [dict(r) for r in conn.execute(
            """SELECT name, phone, visit_count, total_spend, last_visit
               FROM customers WHERE visit_count > 1
               ORDER BY visit_count DESC, total_spend DESC LIMIT ?""",
            (limit,)).fetchall()]
        return {**base,
                "query_ran": "repeat vs new this month + top regulars "
                             "(fixed query, phones masked)",
                "answer": f"This month: {data['new_customers']} new customers "
                          f"and {data['repeat_customers_active']} repeat "
                          f"customers visited.",
                "rows": [{"new_customers": data["new_customers"],
                          "repeat_customers_active":
                              data["repeat_customers_active"]}] + _mask_rows(rows)}

    if intent == "inactive_customers":
        days = params.get("days", 45)
        seg = core.inactive_customers(conn, days, limit=limit, offset=offset)
        return {**base, **_page(seg["customers"], seg["total"], params),
                "query_ran": f"SELECT customers WHERE last_visit <= today-{days}d "
                             f"AND consent_marketing=1 (total={seg['total']})",
                "answer": f"{seg['total']} customers have not visited in "
                          f"{days}+ days. Showing {len(seg['customers'])} "
                          f"longest-inactive (phones masked).",
                "rows": _mask_rows(seg["customers"])}

    if intent in ("coupon_redemptions", "top_offer_redemptions"):
        rows = [dict(r) for r in conn.execute(
            """SELECT o.coupon_code, o.title, o.discount_percent,
                      COUNT(r.id) AS redemptions, o.starts_on, o.ends_on,
                      o.status
               FROM offers o LEFT JOIN redemptions r ON r.offer_id = o.id
                 AND date(r.redeemed_at) BETWEEN ? AND ?
               GROUP BY o.id ORDER BY redemptions DESC, o.id ASC LIMIT ?""",
            (start, end, limit)).fetchall()]
        total = sum(r["redemptions"] for r in rows)
        return {**base,
                "query_ran": "SELECT offers LEFT JOIN redemptions in range "
                             "GROUP BY offer (fixed query)",
                "answer": f"{total} coupon redemptions {label} "
                          f"(owner-created codes only).",
                "rows": rows}

    if intent == "kitchen_orders":
        counts = [dict(r) for r in conn.execute(
            """SELECT status, COUNT(*) AS orders FROM orders
               WHERE date(placed_at) BETWEEN ? AND ? GROUP BY status""",
            (start, end)).fetchall()]
        active = [dict(r) for r in conn.execute(
            """SELECT o.id AS order_id, t.label AS table_label, o.status,
                      o.payment_status, o.total_paise, o.placed_at
               FROM orders o JOIN cafe_tables t ON t.id = o.table_id
               WHERE o.status IN ('placed','accepted','preparing','ready')
               ORDER BY o.placed_at ASC LIMIT ?""", (limit,)).fetchall()]
        return {**base,
                "query_ran": "SELECT order status counts in range + active "
                             "kitchen queue (fixed query)",
                "answer": f"{len(active)} orders in the kitchen queue right "
                          f"now; status counts {label} in the table.",
                "rows": counts, "active_orders": active}

    if intent == "staff_actions":
        rows = []
        if _table_exists(conn, "reservation_reallocations"):
            rows += [{"action": f"late_guest_{r['action']}",
                      "staff": r["staff_username"],
                      "detail": f"{r['original_table_code']} -> "
                                f"{r['new_table_code'] or 'waitlist'}",
                      "at": r["created_at"]}
                     for r in conn.execute(
                         """SELECT * FROM reservation_reallocations
                            WHERE date(created_at) BETWEEN ? AND ?
                            ORDER BY id DESC LIMIT ?""",
                         (start, end, limit)).fetchall()]
        rows += [{"action": "guest_check_in", "staff": r["checked_in_by"],
                  "detail": f"booking {r['confirmation_code']} table "
                            f"{r['table_code']}",
                  "at": r["checked_in_at"]}
                 for r in conn.execute(
                     """SELECT confirmation_code, table_code, checked_in_by,
                               checked_in_at FROM reservations
                        WHERE checked_in_at IS NOT NULL
                          AND date(checked_in_at) BETWEEN ? AND ?
                        ORDER BY checked_in_at DESC LIMIT ?""",
                     (start, end, limit)).fetchall()]
        if _orders_ready(conn):
            rows += [{"action": "cash_marked_received",
                      "staff": r["marked_by"],
                      "detail": f"order #{r['order_id']} {_rupees(r['amount_paise'])}",
                      "at": r["paid_at"]}
                     for r in conn.execute(
                         """SELECT order_id, amount_paise, marked_by, paid_at
                            FROM payments
                            WHERE method='cash' AND status='paid'
                              AND marked_by IS NOT NULL
                              AND date(paid_at) BETWEEN ? AND ?
                            ORDER BY paid_at DESC LIMIT ?""",
                         (start, end, limit)).fetchall()]
        rows.sort(key=lambda r: r["at"] or "", reverse=True)
        return {**base,
                "query_ran": "staff audit union: reallocations + check-ins + "
                             "cash marked, in range (fixed query)",
                "answer": f"{len(rows[:limit])} staff actions {label}.",
                "rows": rows[:limit]}

    if intent == "feedback":
        only_today = label == "today"
        rows = core.recent_feedback(conn, limit, only_today=only_today)
        avg_row = conn.execute(
            "SELECT AVG(rating) a, COUNT(*) n FROM feedback"
            + (" WHERE date(created_at) = ?" if only_today else
               " WHERE date(created_at) BETWEEN ? AND ?"),
            (start,) if only_today else (start, end)).fetchone()
        avg = round(avg_row["a"], 2) if avg_row["a"] else None
        scope = "today" if only_today else label
        return {**base,
                "query_ran": f"SELECT AVG(rating), COUNT(*) FROM feedback "
                             f"({scope}) + latest {limit}",
                "answer": f"Average rating {scope}: {avg} from "
                          f"{avg_row['n']} feedback entries.",
                "rows": rows}

    if intent == "customer_lookup":
        phone = params.get("phone")
        if not phone:
            return {**base, "query_ran": "no query ran",
                    "answer": "Give me the customer's 10-digit phone number "
                              "to look them up.", "rows": []}
        cust = conn.execute(
            """SELECT name, phone, email, visit_count, total_spend,
                      last_visit, no_show_count, created_at
               FROM customers WHERE phone = ?""", (phone,)).fetchone()
        if not cust:
            return {**base, "query_ran": "SELECT customer WHERE phone = ? "
                                         "(parameterised)",
                    "answer": f"No customer found for {mask_phone(phone)}.",
                    "rows": []}
        bookings = [dict(r) for r in conn.execute(
            """SELECT confirmation_code AS booking, date, time, table_code,
                      party_size, status, token_status
               FROM reservations WHERE phone = ?
               ORDER BY date DESC LIMIT ?""", (phone, limit)).fetchall()]
        orders = []
        if _orders_ready(conn):
            orders = [dict(r) for r in conn.execute(
                """SELECT o.id AS order_id, t.label AS table_label, o.status,
                          o.payment_status, o.total_paise, o.placed_at
                   FROM orders o JOIN cafe_tables t ON t.id = o.table_id
                   JOIN customers c ON c.id = o.customer_id
                   WHERE c.phone = ? ORDER BY o.id DESC LIMIT ?""",
                (phone, limit)).fetchall()]
        row = dict(cust)
        if not unmask:
            row["phone"] = mask_phone(row["phone"])
            row.pop("email", None)
        return {**base,
                "query_ran": "SELECT customer + bookings + orders WHERE "
                             "phone = ? (parameterised)",
                "answer": f"{cust['name']}: {cust['visit_count']} visits, "
                          f"₹{cust['total_spend']:,} total spend, last visit "
                          f"{cust['last_visit'] or 'never'}.",
                "rows": [row], "bookings": bookings, "orders": orders}

    return execute(conn, "help", params, role)


def answer(conn, query, role="owner", staff_username=None, settings=None,
           limit=None, offset=None):
    """Classify (Groq if configured, else rules) + execute + audit-log.
    Provider failure always falls back to rules and says so."""
    ensure_assistant_schema(conn)
    started = time.perf_counter()
    provider = "rules"
    intent, params = classify_rules(query)
    if intent == "mutation_blocked":
        result = {"intent": "mutation_blocked",
                  "query_ran": "no query ran — read-only assistant",
                  "answer": "I can only read and report data — I never delete, "
                            "update or change entries. Ask me to show the "
                            "data instead, e.g. 'show today's transactions'.",
                  "rows": [],
                  "date_range": {"start": params["start"],
                                 "end": params["end"],
                                 "label": params["range_label"]}}
    else:
        if settings and settings.get("groq_api_key"):
            try:
                intent, params = classify_groq(query, settings)
                provider = "groq"
            except ai_providers.ProviderError as e:
                provider = f"rules (Groq unavailable: {e}; fell back)"
        if limit is not None:
            params["limit"] = max(1, min(int(limit), MAX_LIMIT))
        if offset is not None:
            params["offset"] = max(0, int(offset))
        cache_key = None
        if intent in CACHEABLE_INTENTS:
            db_file = conn.execute("PRAGMA database_list").fetchone()[2]
            cache_key = hashlib.sha256(json.dumps(
                [db_file, intent, params, role], sort_keys=True,
                default=str).encode()).hexdigest()
            with _CACHE_LOCK:
                hit = _CACHE.get(cache_key)
            if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
                result = dict(hit[1])
                result["cache_hit"] = True
                result["provider"] = provider
                result["read_only"] = True
                result["timing_ms"] = round(
                    (time.perf_counter() - started) * 1000, 1)
                return result
        result = execute(conn, intent, params, role=role)
        result["cache_hit"] = False
        if cache_key:
            with _CACHE_LOCK:
                _CACHE[cache_key] = (time.time(), dict(result))
    result["provider"] = provider
    result["read_only"] = True
    result["timing_ms"] = round((time.perf_counter() - started) * 1000, 1)
    conn.execute(
        """INSERT INTO ai_query_log
           (staff_username, role, question, intent, provider, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (staff_username, role, (query or "")[:500], result["intent"],
         provider, core._now()))
    conn.commit()
    return result
