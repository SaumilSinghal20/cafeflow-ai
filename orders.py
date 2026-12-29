"""CafeFlow AI order engine (QR ordering backend, Phase B2).

Same style as core.py: service functions taking a DB connection, raising
typed errors, no Flask/HTTP knowledge. Money is integer paise everywhere.
Payments are mocked (online_mock / cash_counter) — no real gateway yet.
Coupon codes remain owner-created only: this module validates codes the
owner already published, it never invents one.
"""
import base64
import hashlib
import hmac
import math
import os
import secrets
from datetime import date, datetime

import core
import coupons

GST_RATE_DEFAULT = 0.05          # restaurant GST; configurable via env in Flask layer
# Table QR tokens are deterministic HMACs, not random DB values. Printed
# codes therefore survive SQLite reseeds/deploys/restarts. The default is a
# clearly labelled DEMO secret only; a real cafe MUST set a long random
# CAFEFLOW_QR_SECRET in the server environment. Rotating that secret is the
# intentional way to invalidate every previously printed table QR.
DEMO_QR_SECRET = "cafeflow-demo-qr-secret-change-me-in-production"
QR_TOKEN_VERSION = "v1"
PARALLEL_STATIONS = 2            # kitchen orders cooked in parallel (wait engine)
ORDER_TRANSITIONS = {
    "accept":    ("placed", "accepted"),
    "preparing": ("accepted", "preparing"),
    "ready":     ("preparing", "ready"),
    "served":    ("ready", "served"),
    "close":     ("served", "closed"),
    "cancel":    ("placed", "cancelled"),
    "fire":      ("scheduled", "accepted"),  # pre-order fired at slot/check-in
    "cancel_scheduled": ("scheduled", "cancelled"),
}

# 12 tables matching the website floor plan: label, zone, seats
TABLES = [
    ("W1", "window", 2), ("W2", "window", 2), ("W3", "window", 2),
    ("C1", "plant corner", 4), ("C2", "lamp corner", 2),
    ("S1", "study counter", 1), ("S2", "study counter", 1), ("S3", "study counter", 1),
    ("G1", "group table", 6),
    ("B1", "bar", 2), ("B2", "bar", 2), ("B3", "bar", 2),
]

# Base prep minutes per menu item (kitchen-tunable later from actuals).
PREP_MINUTES = {
    "Taj Spanish Iced Latte": 5, "Vietnamese Cold Brew": 4, "Basque Cheesecake": 3,
    "Cappuccino": 4, "Cafe Latte": 4, "Hot Spanish Latte": 4, "Masala Chai": 5,
    "Iced Brown Sugar Latte": 5, "Strawberry Matcha": 5, "Dirty Matcha": 6,
    "Cold Brew Tonic": 4, "Butter Croissant": 3, "Tiramisu": 3,
    "Brownie with Ice Cream": 6, "Avocado Toast": 8, "Grilled Sandwich": 8,
    "Pesto Pasta": 15, "Alfredo Pasta": 15,
}

ORDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    description TEXT,
    price_paise INTEGER NOT NULL,
    veg INTEGER NOT NULL DEFAULT 1,
    tag TEXT DEFAULT '',
    img TEXT,
    prep_time_min INTEGER NOT NULL DEFAULT 5,
    available INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cafe_tables (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL UNIQUE,
    zone TEXT NOT NULL,
    seats INTEGER NOT NULL,
    qr_token TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS table_sessions (
    id INTEGER PRIMARY KEY,
    table_id INTEGER NOT NULL REFERENCES cafe_tables(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    consent_marketing INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open',
    opened_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES table_sessions(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    table_id INTEGER NOT NULL REFERENCES cafe_tables(id),
    status TEXT NOT NULL DEFAULT 'placed',
    payment_status TEXT NOT NULL DEFAULT 'pending',
    payment_method TEXT NOT NULL,
    subtotal_paise INTEGER NOT NULL,
    discount_paise INTEGER NOT NULL DEFAULT 0,
    booking_token_adjustment_paise INTEGER NOT NULL DEFAULT 0,
    token_excess_paise INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'qr',  -- qr | preorder
    scheduled_for TEXT,
    reservation_id INTEGER,
    gst_paise INTEGER NOT NULL DEFAULT 0,
    total_paise INTEGER NOT NULL,
    coupon_code TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    estimated_minutes INTEGER,
    placed_at TEXT NOT NULL,
    accepted_at TEXT, preparing_at TEXT, ready_at TEXT, served_at TEXT,
    closed_at TEXT, cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
    name_snapshot TEXT NOT NULL,
    price_paise_snapshot INTEGER NOT NULL,
    qty INTEGER NOT NULL,
    notes TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    method TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    gateway_txn_id TEXT,
    marked_by TEXT,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE TABLE IF NOT EXISTS service_requests (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES table_sessions(id),
    table_id INTEGER NOT NULL REFERENCES cafe_tables(id),
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_service_open ON service_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, placed_at);
CREATE INDEX IF NOT EXISTS idx_orders_session ON orders(session_id);
CREATE INDEX IF NOT EXISTS idx_sessions_table ON table_sessions(table_id, status);
"""


class OrderError(ValueError):
    """Validation/business error -> HTTP 400."""


class OrderConflictError(OrderError):
    """State conflict (invalid transition, unpaid close) -> HTTP 409."""


class OrderNotFoundError(OrderError):
    """-> HTTP 404."""


class InvalidTableTokenError(OrderError):
    """QR link is missing, stale, rotated, or for another table."""


def qr_secret_from_env():
    return os.environ.get("CAFEFLOW_QR_SECRET") or DEMO_QR_SECRET


def table_qr_token(table_label, qr_secret=None):
    """Stable, unguessable-enough token for one printed table QR.

    HMAC-SHA256(secret, version + table label), truncated to 144 bits and
    URL-safe encoded. Same secret + label always gives the same token,
    including after the demo database is deleted and reseeded.
    """
    label = (table_label or "").strip().upper()
    secret = (qr_secret or qr_secret_from_env()).encode("utf-8")
    message = f"cafeflow-table-qr:{QR_TOKEN_VERSION}:{label}".encode("utf-8")
    digest = hmac.new(secret, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:18]).decode("ascii").rstrip("=")


def _now():
    return core.cafe_now().replace(tzinfo=None).isoformat(timespec="seconds")


def _session_token_hash(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def _issue_session_token(conn, session_id):
    """Unguessable per-session credential, returned as '<id>.<token>' in
    the session_id field. Only its hash is stored. Guessing sequential
    ids (1, 2, 3...) no longer grants ordering under another guest."""
    token = secrets.token_urlsafe(24)
    conn.execute("UPDATE table_sessions SET session_token_hash=? WHERE id=?",
                 (_session_token_hash(token), session_id))
    conn.commit()
    return f"{session_id}.{token}"


def resolve_session(conn, session_ref, require_open=True):
    """Validate '<id>.<token>' session credential -> session row or None."""
    ref = str(session_ref or "")
    if "." not in ref:
        return None
    sid, _, token = ref.partition(".")
    if not sid.isdigit() or not token:
        return None
    q = "SELECT * FROM table_sessions WHERE id=?"
    if require_open:
        q += " AND status='open'"
    row = conn.execute(q, (int(sid),)).fetchone()
    if not row or not row["session_token_hash"]:
        return None
    if not secrets.compare_digest(_session_token_hash(token),
                                  row["session_token_hash"]):
        return None
    return row


def ensure_order_schema(conn, qr_secret=None):
    """Create order tables + seed menu/tables if missing. Idempotent;
    safe to run on every app startup (Render free tier reseeds anyway)."""
    conn.executescript(ORDER_SCHEMA)
    coupons.ensure_coupon_schema(conn)
    scols = [r[1] for r in conn.execute("PRAGMA table_info(table_sessions)")]
    if scols and "session_token_hash" not in scols:
        conn.execute("ALTER TABLE table_sessions "
                     "ADD COLUMN session_token_hash TEXT")
    for col, ddl in [("booking_token_adjustment_paise",
                      "INTEGER NOT NULL DEFAULT 0"),
                     ("token_excess_paise", "INTEGER NOT NULL DEFAULT 0"),
                     ("kind", "TEXT NOT NULL DEFAULT 'qr'"),
                     ("scheduled_for", "TEXT"),
                     ("reservation_id", "INTEGER")]:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(orders)")]
        if col not in cols:
            conn.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
    for m in core.MENU:
        conn.execute(
            """INSERT OR IGNORE INTO menu_items
               (name, category, description, price_paise, veg, tag, img, prep_time_min)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (m["item"], m["category"], m["desc"], int(m["price"]) * 100,
             1 if m["veg"] else 0, m.get("tag", ""), m.get("img"),
             PREP_MINUTES.get(m["item"], 5)),
        )
    for label, zone, seats in TABLES:
        token = table_qr_token(label, qr_secret)
        conn.execute(
            "INSERT OR IGNORE INTO cafe_tables (label, zone, seats, qr_token) "
            "VALUES (?, ?, ?, ?)",
            (label, zone, seats, token),
        )
        # Migrate pre-fix random tokens (and intentional secret rotations)
        # to the deterministic token for the configured secret. Existing
        # sessions/orders keep their table_id; only future QR scans use it.
        conn.execute(
            "UPDATE cafe_tables SET qr_token = ? WHERE label = ? AND qr_token <> ?",
            (token, label, token),
        )
    conn.commit()


# Menu photos: Pexels CDN is primary (local /img copies are not deployed to
# Render and would 404). Same verified URLs as static/app.js PHOTOS map.
def _px(photo_id, w=800):
    return (f"https://images.pexels.com/photos/{photo_id}/"
            f"pexels-photo-{photo_id}.jpeg?auto=compress&cs=tinysrgb&w={w}")


PHOTO_CDN = {
    "iced-latte.jpg": _px(9454726), "croissant.jpg": _px(35135152),
    "cappuccino.jpg": _px(2112749), "barista.jpg": _px(312420),
    "chai.jpg": _px(5947062), "matcha.jpg": _px(32713603),
    "brownie.jpg": _px(9778158), "sandwich.jpg": _px(31402793),
    "pasta.jpg": "https://images.pexels.com/photos/19098019/"
                 "pexels-photo-19098019.png?auto=compress&cs=tinysrgb&w=800",
}


def photo_cdn_url(img):
    if not img:
        return None
    if img.startswith("http"):
        return img
    return PHOTO_CDN.get(img.rsplit("/", 1)[-1], img)


# --------------------------------------------------------------------- menu
CATEGORY_ORDER = ["Signature", "Coffee", "Cold & Matcha",
                  "Bakes & Desserts", "All-Day Kitchen"]


def order_menu(conn):
    rows = conn.execute(
        "SELECT * FROM menu_items WHERE available = 1 ORDER BY id").fetchall()
    rows = sorted(rows, key=lambda r: (
        CATEGORY_ORDER.index(r["category"])
        if r["category"] in CATEGORY_ORDER else len(CATEGORY_ORDER), r["id"]))
    offers_map = coupons.active_dish_offers(conn)
    hl = coupons.active_highlight(conn)
    items = []
    for r in rows:
        d = coupons.effective_item(conn, dict(r), offers_map, hl)
        d["price_rupees"] = d["price_paise"] / 100
        d["original_price_rupees"] = d["original_price_paise"] / 100
        d["veg"] = bool(d["veg"])
        d["available"] = bool(d["available"])
        d["img"] = photo_cdn_url(d["img"])
        items.append(d)
    # Highlighted dish first (QR menu top), then category order.
    items.sort(key=lambda d: (0 if d.get("highlighted") else 1,))
    sale = coupons.sale_feed(conn)
    for d in sale["dish_offers"]:
        d["img"] = photo_cdn_url(d.get("img"))
    return {"items": items, "gst_rate": GST_RATE_DEFAULT,
            "highlight": hl, "sale": sale,
            "note": "Prices exclude GST; GST added at checkout."}


def demo_tables(conn):
    """Demo-only: table list WITH tokens so the /order demo picker can open a
    session without a printed QR. Gated by DEMO_MODE in the blueprint."""
    zone_rank = {"window": 0, "plant corner": 1, "lamp corner": 2,
                 "study counter": 3, "group table": 4, "bar": 5}
    tables = sorted(list_tables(conn, include_tokens=True),
                    key=lambda t: (zone_rank.get(t["zone"], 9), t["label"]))
    return {"demo": True,
            "note": "Demo mode — in the cafe this comes from scanning the table QR.",
            "tables": tables}


def list_tables(conn, include_tokens=False):
    rows = conn.execute("SELECT * FROM cafe_tables ORDER BY label").fetchall()
    out = []
    for r in rows:
        d = {"label": r["label"], "zone": r["zone"], "seats": r["seats"],
             "status": r["status"]}
        if include_tokens:
            d["qr_token"] = r["qr_token"]
            d["qr_path"] = f"/order?table={r['label']}&token={r['qr_token']}"
        out.append(d)
    return out


# ------------------------------------------------------------------ session
def open_session(conn, table_label, token, name, phone, consent=False):
    """QR scan entry point. Validates the table token (fake-order guard),
    upserts the customer by phone (Mehmaan Memory seed) and opens/reuses a
    table session."""
    name = (name or "").strip()
    phone = (phone or "").strip()
    if not name or not phone:
        raise OrderError("Name and phone are required.")
    if len(phone) < 10 or not phone.replace("+", "").replace(" ", "").isdigit():
        raise OrderError("Enter a valid phone number.")
    table = conn.execute(
        "SELECT * FROM cafe_tables WHERE label = ? AND status = 'active'",
        ((table_label or "").strip().upper(),),
    ).fetchone()
    if not table or not token or not secrets.compare_digest(
            str(token), table["qr_token"]):
        raise InvalidTableTokenError(
            "This table QR link is no longer valid. Please scan the code "
            "on your table again.")

    existing_customer = conn.execute(
        "SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    customer_id = core.upsert_customer(conn, name, phone)
    customer = conn.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()

    # Reuse an open session for the same table+phone (page refresh / rescan).
    session = conn.execute(
        """SELECT * FROM table_sessions
           WHERE table_id = ? AND phone = ? AND status = 'open'
           ORDER BY id DESC LIMIT 1""",
        (table["id"], phone),
    ).fetchone()
    if not session:
        cur = conn.execute(
            """INSERT INTO table_sessions
               (table_id, customer_id, name, phone, consent_marketing, opened_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (table["id"], customer_id, name, phone, 1 if consent else 0, _now()),
        )
        conn.commit()
        session = conn.execute(
            "SELECT * FROM table_sessions WHERE id = ?", (cur.lastrowid,)).fetchone()
    if consent:
        conn.execute("UPDATE customers SET consent_marketing = 1 WHERE id = ?",
                     (customer_id,))
        conn.commit()

    usual = conn.execute(
        """SELECT oi.name_snapshot AS item, COUNT(*) AS n
           FROM order_items oi JOIN orders o ON o.id = oi.order_id
           WHERE o.customer_id = ? AND o.status IN ('served','closed')
           GROUP BY oi.name_snapshot ORDER BY n DESC LIMIT 1""",
        (customer_id,),
    ).fetchone()
    returning = bool(existing_customer and (customer["visit_count"] or 0) > 0)
    return {
        "session_id": _issue_session_token(conn, session["id"]),
        "table_label": table["label"],
        "zone": table["zone"],
        "customer": {
            "id": customer_id, "name": customer["name"], "phone": phone,
            "returning": returning,
            "visit_count": customer["visit_count"],
            "last_visit": customer["last_visit"],
            "usual_item": usual["item"] if usual else None,
        },
        "welcome": (f"Welcome back, {customer['name'].split()[0]}!" if returning
                    else f"Welcome to Brew & Bean, {name.split()[0]}!"),
    }


# ------------------------------------------------------------------- coupon
def _eligible_subtotal(offer_category, line_items):
    """Legacy helper kept for compatibility; v2 rules live in coupons.py."""
    rules = {"eligible_type": "all", "legacy_category": (offer_category or "").lower()}
    if rules["legacy_category"] in ("everything", "entire menu", "all items", ""):
        rules.pop("legacy_category")
    return sum(i["price_paise"] * q for i, q, *_ in line_items
               if coupons.line_is_eligible(rules, i))


def _validate_coupon(conn, coupon_code, phone, customer_id):
    """Same rules as core.redeem_coupon (live, audience eligibility,
    per-customer limit) but returns the offer without recording yet —
    redemption is recorded inside the order transaction."""
    coupons.ensure_coupon_schema(conn)
    code = (coupon_code or "").strip().upper()
    offer = conn.execute(
        "SELECT * FROM offers WHERE coupon_code = ?", (code,)).fetchone()
    if not offer:
        raise OrderError("Invalid coupon code.")
    status = core.offer_status(offer)
    if status != "live":
        raise OrderError(f"This coupon is not active (status: {status}).")
    if offer["audience"] == "inactive":
        eligible = conn.execute(
            """SELECT 1 FROM campaign_recipients cr
               JOIN campaigns c ON c.id = cr.campaign_id
               WHERE c.offer_id = ? AND cr.customer_id = ?""",
            (offer["id"], customer_id),
        ).fetchone() is not None
        if not eligible:
            raise OrderError(
                "This is a private offer and this phone number is not on the eligible list.")
    used = conn.execute(
        "SELECT COUNT(*) AS n FROM redemptions WHERE offer_id = ? AND phone = ?",
        (offer["id"], phone),
    ).fetchone()["n"]
    if used >= offer["per_customer_limit"]:
        raise OrderError("This coupon has already been redeemed by this customer.")
    total_limit = offer["total_redemption_limit"] \
        if "total_redemption_limit" in offer.keys() else None
    if total_limit:
        total_used = conn.execute(
            "SELECT COUNT(*) AS n FROM redemptions WHERE offer_id = ?",
            (offer["id"],)).fetchone()["n"]
        if total_used >= total_limit:
            raise OrderError(
                "This coupon has reached its total redemption limit.")
    return offer


def normalize_coupon_codes(coupon_code=None, coupon_codes=None):
    """Exactly ONE coupon per bill, server-enforced."""
    codes = []
    if coupon_codes:
        if not isinstance(coupon_codes, list):
            raise OrderError("coupon_codes must be a list.")
        codes += [str(c).strip().upper() for c in coupon_codes if str(c).strip()]
    if coupon_code and str(coupon_code).strip():
        codes.append(str(coupon_code).strip().upper())
    codes = list(dict.fromkeys(codes))
    if len(codes) > 1:
        raise OrderError(
            "Only one coupon can be used per bill. Remove one and retry.")
    return codes[0] if codes else None


def coupon_discount_detail(conn, code, phone, customer_id, line_items):
    """Coupon Builder v2: eligible-items-only discount, min order, cap,
    flat/full types, item-level allocations. Welcome unchanged.
    Returns dict(discount, allocations, offer, welcome, terms,
    eligible_subtotal)."""
    lines = [(i, q) for i, q, *_ in line_items]
    subtotal = sum(i["price_paise"] * q for i, q in lines)
    empty = {"discount_paise": 0, "allocations": [0] * len(lines),
             "offer": None, "welcome": None, "terms": "",
             "eligible_subtotal_paise": 0}
    if not code:
        return empty
    if code.startswith("WELCOME-"):
        w = conn.execute("SELECT * FROM welcome_coupons WHERE code=?",
                         (code,)).fetchone()
        if not w or w["phone"] != phone:
            raise OrderError("This welcome coupon belongs to another phone number.")
        if w["status"] == "used":
            raise OrderError("Welcome coupon already used — it works only once.")
        if w["status"] != "issued":
            raise OrderError("Welcome coupon is reserved in another checkout.")
        rules = {"discount_type": "percent",
                 "discount_percent": int(w["percent"]),
                 "max_discount_paise": int(w["cap_paise"]),
                 "eligible_type": "all", "min_order_paise": 0}
        discount, allocations, eligible = coupons.compute_discount(
            rules, lines, subtotal)
        return {"discount_paise": discount, "allocations": allocations,
                "offer": None, "welcome": w,
                "terms": f"{w['percent']}% off all items · up to "
                         f"{coupons.rupees(w['cap_paise'])} (welcome)",
                "eligible_subtotal_paise": eligible}
    offer = _validate_coupon(conn, code, phone, customer_id)
    rules = coupons.rules_from_offer(offer)
    try:
        discount, allocations, eligible = coupons.compute_discount(
            rules, lines, subtotal)
    except coupons.CouponRuleError as e:
        raise OrderError(str(e))
    return {"discount_paise": discount, "allocations": allocations,
            "offer": offer, "welcome": None,
            "terms": rules.get("terms") or coupons.terms_text(rules, conn=conn),
            "eligible_subtotal_paise": eligible}


def coupon_discount(conn, code, phone, customer_id, line_items):
    """Back-compat wrapper: (discount, offer, welcome)."""
    d = coupon_discount_detail(conn, code, phone, customer_id, line_items)
    return d["discount_paise"], d["offer"], d["welcome"]


def build_line_items(conn, items):
    """Resolve cart entries to effective-price menu lines.

    Shared by QR orders, reservation pre-orders and coupon previews so
    dish-offer prices and validation can never drift between surfaces.
    """
    if not items or not isinstance(items, list):
        raise OrderError("Add at least one item.")
    offers_map = coupons.active_dish_offers(conn)
    highlight = coupons.active_highlight(conn)
    line_items = []
    for entry in items:
        if not isinstance(entry, dict):
            raise OrderError("Each item must be an object with menu_item_id and qty.")
        qty = entry.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 20:
            raise OrderError("Quantity must be between 1 and 20.")
        item = conn.execute(
            "SELECT * FROM menu_items WHERE id = ?", (entry.get("menu_item_id"),)
        ).fetchone()
        if not item:
            raise OrderError(f"Menu item {entry.get('menu_item_id')} not found.")
        if not item["available"]:
            raise OrderError(f"{item['name']} is sold out right now.")
        line_items.append((coupons.effective_item(
            conn, dict(item), offers_map, highlight),
            qty, str(entry.get("notes") or "")[:200]))
    return line_items


def price_cart(conn, items, coupon_code, phone, customer_id,
               gst_rate=GST_RATE_DEFAULT, coupon_codes=None):
    """Single source of truth for cart money.

    Coupon preview, QR order placement and reservation pre-order checkout
    all call this function, so the discount/GST/total a customer sees
    before paying is exactly what the server records on the order.
    Internal objects are underscore-prefixed and stripped by API routes.
    """
    line_items = build_line_items(conn, items)
    code = normalize_coupon_codes(coupon_code, coupon_codes)
    subtotal = sum(i["price_paise"] * q for i, q, _ in line_items)
    detail = coupon_discount_detail(conn, code, phone, customer_id, line_items)
    discount = detail["discount_paise"]
    taxable = subtotal - discount
    gst = round(taxable * gst_rate)
    return {
        "coupon_code": code,
        "coupon_terms": detail["terms"],
        "subtotal_paise": subtotal,
        "eligible_subtotal_paise": detail["eligible_subtotal_paise"],
        "discount_paise": discount,
        "taxable_paise": taxable,
        "gst_rate": gst_rate,
        "gst_paise": gst,
        "total_paise": taxable + gst,
        "items": [{
            "menu_item_id": item["id"], "name": item["name"], "qty": qty,
            "price_paise": item["price_paise"],
            "line_total_paise": item["price_paise"] * qty,
            "discount_paise": allocation,
        } for (item, qty, _), allocation in zip(line_items, detail["allocations"])],
        "_line_items": line_items,
        "_allocations": detail["allocations"],
        "_offer": detail["offer"],
        "_welcome": detail["welcome"],
    }


def public_price_preview(priced):
    return {k: v for k, v in priced.items() if not k.startswith("_")}


def preview_order_coupon(conn, session_id, items, coupon_code=None,
                         gst_rate=GST_RATE_DEFAULT, coupon_codes=None):
    session = resolve_session(conn, session_id)
    if not session:
        raise OrderError("Session not found or closed. Please scan the table QR again.")
    priced = price_cart(conn, items, coupon_code, session["phone"],
                        session["customer_id"], gst_rate, coupon_codes)
    return public_price_preview(priced)


# -------------------------------------------------------------- wait engine
def estimate_wait_minutes(conn, own_longest_prep, exclude_order_id=None):
    """waiting = ceil(queue_load / parallel_stations) + own longest prep.
    queue_load = sum of longest-prep across accepted/preparing orders."""
    rows = conn.execute(
        """SELECT o.id, MAX(mi.prep_time_min) AS longest
           FROM orders o
           JOIN order_items oi ON oi.order_id = o.id
           JOIN menu_items mi ON mi.id = oi.menu_item_id
           WHERE o.status IN ('accepted','preparing')
           GROUP BY o.id"""
    ).fetchall()
    queue_load = sum(r["longest"] or 0 for r in rows if r["id"] != exclude_order_id)
    return math.ceil(queue_load / PARALLEL_STATIONS) + int(own_longest_prep)


def _wait_range(estimate):
    return {"estimated_minutes": estimate,
            "wait_range_minutes": [max(2, estimate - 3), estimate + 3]}


# ------------------------------------------------------------------- orders
def _order_dict(conn, order_row):
    items = conn.execute(
        """SELECT menu_item_id, name_snapshot AS name, price_paise_snapshot AS price_paise,
                  list_price_paise_snapshot AS list_price_paise,
                  discount_paise, qty, notes
           FROM order_items WHERE order_id = ? ORDER BY id""",
        (order_row["id"],),
    ).fetchall()
    table = conn.execute("SELECT label FROM cafe_tables WHERE id = ?",
                         (order_row["table_id"],)).fetchone()
    d = dict(order_row)
    d["table_label"] = table["label"] if table else None
    d["items"] = [dict(i) for i in items]
    d["total_rupees"] = d["total_paise"] / 100
    d.setdefault("kind", "qr")
    d["non_refundable"] = bool(
        d.get("kind") == "qr"
        and d["status"] in ("accepted", "preparing", "ready", "served", "closed")
        and d["payment_status"] in ("paid", "captured"))
    d["refund_copy"] = (
        "Food payment is non-refundable."
        if d.get("kind") == "qr" else
        "Food payment is non-refundable. No table charge was taken — "
        "your food payment confirmed the seat.")
    return d


def place_order(conn, session_id, items, payment_method, idempotency_key,
                coupon_code=None, gst_rate=GST_RATE_DEFAULT, coupon_codes=None,
                allow_mock=True):
    """Place a QR order in one transaction. Server computes all money.
    online_mock: auto-paid -> accepted (kitchen queue).
    cash_counter: payment pending -> placed (staff accept fires kitchen)."""
    if not idempotency_key or len(str(idempotency_key)) < 8:
        raise OrderError("idempotency_key is required (UUID per checkout attempt).")
    existing = conn.execute(
        "SELECT * FROM orders WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()
    if existing:
        owner = resolve_session(conn, session_id, require_open=False)
        if not owner or owner["id"] != existing["session_id"]:
            raise OrderError(
                "Session not found or closed. Please scan the table QR again.")
        d = _order_dict(conn, existing)
        d["idempotent_replay"] = True
        return d, False

    if payment_method not in ("online_mock", "cash_counter", "razorpay"):
        raise OrderError(
            "payment_method must be 'online_mock', 'cash_counter' or 'razorpay'.")
    if payment_method == "online_mock" and not allow_mock:
        raise OrderError(
            "Demo mock payment is disabled. Please pay online or at the "
            "counter.")
    session = resolve_session(conn, session_id)
    if not session:
        raise OrderError("Session not found or closed. Please scan the table QR again.")
    priced = price_cart(conn, items, coupon_code, session["phone"],
                        session["customer_id"], gst_rate, coupon_codes)
    line_items = priced["_line_items"]
    coupon_code = priced["coupon_code"]
    subtotal = priced["subtotal_paise"]
    discount, offer, welcome = (priced["discount_paise"], priced["_offer"],
                                priced["_welcome"])
    allocations = priced["_allocations"]
    gst = priced["gst_paise"]
    total = priced["total_paise"]
    # Booking-token credit is resolved inside the write transaction below
    # (checked-in reservation for this table+phone only). No check-in,
    # no deduction — a walk-in at the same table gets nothing.
    own_longest = max(i["prep_time_min"] for i, _, _ in line_items)
    estimate = estimate_wait_minutes(conn, own_longest)

    paid = payment_method == "online_mock"
    # razorpay: placed + payment_status 'created' until capture fires kitchen
    status = "accepted" if paid else "placed"
    now = _now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Re-check idempotency inside the write transaction (double-tap race).
        existing = conn.execute(
            "SELECT * FROM orders WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if existing:
            conn.rollback()
            d = _order_dict(conn, existing)
            d["idempotent_replay"] = True
            return d, False
        # Verified check-in credit: first bill for the checked-in
        # table+phone deducts the paid token, capped at the bill total.
        # Re-queried under BEGIN IMMEDIATE so two orders cannot both spend it.
        table_label = conn.execute(
            "SELECT label FROM cafe_tables WHERE id=?",
            (session["table_id"],)).fetchone()["label"]
        credit = conn.execute(
            """SELECT * FROM reservations
               WHERE table_code=? AND phone=? AND date=?
                 AND checkin_status='checked_in'
                 AND token_status='paid' AND token_credit_order_id IS NULL
               ORDER BY id LIMIT 1""",
            (table_label, session["phone"], core.today().isoformat()),
        ).fetchone()
        token_adjustment = 0
        token_excess = 0
        reservation_id = None
        if credit:
            token_adjustment = min(int(credit["token_amount_paise"]), total)
            token_excess = int(credit["token_amount_paise"]) - token_adjustment
            reservation_id = credit["id"]
            total -= token_adjustment
        cur = conn.execute(
            """INSERT INTO orders
               (session_id, customer_id, table_id, status, payment_status,
                payment_method, subtotal_paise, discount_paise,
                booking_token_adjustment_paise, token_excess_paise, reservation_id, gst_paise,
                total_paise, coupon_code, idempotency_key, estimated_minutes,
                placed_at, accepted_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session["id"], session["customer_id"], session["table_id"], status,
             "paid" if paid else ("created" if payment_method == "razorpay"
                                   else "pending"),
             payment_method, subtotal, discount, token_adjustment, token_excess,
             reservation_id,
             gst, total, coupon_code,
             idempotency_key, estimate, now, now if paid else None),
        )
        if reservation_id:
            conn.execute(
                """UPDATE reservations SET checkin_status='redeemed',
                   token_credit_order_id=?,
                   token_status=CASE WHEN ? > 0 THEN 'credit' ELSE token_status END
                   WHERE id=?""",
                (cur.lastrowid, token_excess, reservation_id))
        order_id = cur.lastrowid
        for (item, qty, notes), alloc in zip(line_items, allocations):
            conn.execute(
                """INSERT INTO order_items
                   (order_id, menu_item_id, name_snapshot, price_paise_snapshot,
                    list_price_paise_snapshot, discount_paise, qty, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, item["id"], item["name"], item["price_paise"],
                 item.get("original_price_paise", item["price_paise"]),
                 alloc, qty, notes),
            )
        conn.execute(
            """INSERT INTO payments
               (order_id, method, amount_paise, status, gateway_txn_id, created_at, paid_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (order_id, payment_method, total,
             "paid" if paid else ("created" if payment_method == "razorpay"
                                   else "pending"),
             f"mock_{secrets.token_hex(8)}" if paid else None, now, now if paid else None),
        )
        if offer:
            conn.execute(
                "INSERT INTO redemptions (offer_id, customer_id, phone, redeemed_at) "
                "VALUES (?, ?, ?, ?)",
                (offer["id"], session["customer_id"], session["phone"], now),
            )
        if welcome:
            cur_w = conn.execute(
                "UPDATE welcome_coupons SET status='used', used_at=?, order_id=? "
                "WHERE id=? AND status='issued'", (now, order_id, welcome["id"]))
            if cur_w.rowcount != 1:
                raise OrderError("Welcome coupon already used — it works only once.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    d = _order_dict(conn, order)
    d["coupon_terms"] = priced["coupon_terms"]
    d["eligible_subtotal_paise"] = priced["eligible_subtotal_paise"]
    d.update(_wait_range(estimate))
    d["message"] = ("Payment successful (mock). Your order is with the kitchen."
                    if paid else
                    "Complete payment to send your order to the kitchen."
                    if payment_method == "razorpay" else
                    "Order placed. Please pay at the counter; staff will confirm shortly.")
    return d, True


def order_status(conn, order_id, session_id):
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    session = resolve_session(conn, session_id, require_open=False)
    if not order or not session or order["session_id"] != session["id"]:
        raise OrderNotFoundError("Order not found for this session.")
    d = _order_dict(conn, order)
    if order["status"] in ("placed", "accepted", "preparing"):
        longest = conn.execute(
            """SELECT MAX(mi.prep_time_min) AS m FROM order_items oi
               JOIN menu_items mi ON mi.id = oi.menu_item_id WHERE oi.order_id = ?""",
            (order_id,),
        ).fetchone()["m"] or 5
        estimate = estimate_wait_minutes(conn, longest, exclude_order_id=order_id)
        d.update(_wait_range(estimate))
    else:
        d["estimated_minutes"] = 0
        d["wait_range_minutes"] = [0, 0]
    return d


# ------------------------------------------------------------------ kitchen
def kitchen_queue(conn):
    rows = conn.execute(
        """SELECT * FROM orders
           WHERE status IN ('placed','accepted','preparing','ready')
           ORDER BY placed_at ASC, id ASC"""
    ).fetchall()
    out = []
    for r in rows:
        d = _order_dict(conn, r)
        d["payment_badge"] = ("PAID" if r["payment_status"] in ("paid", "captured")
                              else "PAYMENT PENDING" if r["payment_status"] in ("created", "authorized", "failed")
                              else "CASH PENDING")
        d["needs_accept"] = r["status"] == "placed"
        out.append(d)
    upcoming = []
    try:
        rows2 = conn.execute(
            """SELECT * FROM orders WHERE kind='preorder'
               AND status='scheduled' AND payment_status IN ('paid','captured')
               ORDER BY scheduled_for ASC, id ASC""").fetchall()
        for r in rows2:
            d = _order_dict(conn, r)
            d["payment_badge"] = "PRE-ORDER PAID"
            d["needs_accept"] = False
            upcoming.append(d)
    except Exception:
        pass
    return {"orders": out, "count": len(out),
            "upcoming_preorders": upcoming,
            "upcoming_count": len(upcoming)}


def transition_order(conn, order_id, action):
    if action not in ORDER_TRANSITIONS:
        raise OrderError(f"Unknown action '{action}'.")
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        raise OrderNotFoundError("Order not found.")
    expected_from, to = ORDER_TRANSITIONS[action]
    if order["status"] != expected_from:
        raise OrderConflictError(
            f"Cannot {action} an order that is '{order['status']}' "
            f"(must be '{expected_from}').")
    if action == "close" and order["payment_status"] not in ("paid", "captured"):
        raise OrderConflictError(
            "Cannot close: payment is still pending. Mark cash received first.")
    now = _now()
    conn.execute(
        f"UPDATE orders SET status = ?, {to}_at = ? WHERE id = ?"
        if to in ("accepted", "preparing", "ready", "served", "closed", "cancelled")
        else "UPDATE orders SET status = ? WHERE id = ?",
        (to, now, order_id) if to in
        ("accepted", "preparing", "ready", "served", "closed", "cancelled")
        else (to, order_id),
    )
    if action == "served":
        # Mehmaan Memory update: visit + spend land on the customer record.
        conn.execute(
            """UPDATE customers
               SET last_visit = ?, visit_count = visit_count + 1,
                   total_spend = total_spend + ?
               WHERE id = ?""",
            (core.today().isoformat(), round(order["total_paise"] / 100),
             order["customer_id"]),
        )
    conn.commit()
    return _order_dict(conn, conn.execute(
        "SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def mark_cash_paid(conn, order_id, marked_by="counter"):
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        raise OrderNotFoundError("Order not found.")
    if order["payment_status"] in ("paid", "captured"):
        raise OrderConflictError("This order is already paid.")
    now = _now()
    conn.execute(
        """UPDATE payments SET status = 'paid', method = 'cash', marked_by = ?,
           paid_at = ? WHERE order_id = ? AND status IN ('pending','created','failed')""",
        (marked_by, now, order_id),
    )
    conn.execute(
        "UPDATE orders SET payment_status = 'paid', payment_method = 'cash_counter' "
        "WHERE id = ?", (order_id,),
    )
    conn.commit()
    return _order_dict(conn, conn.execute(
        "SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


# -------------------------------------------------------------------- owner
def owner_orders_summary(conn):
    today = core.today().isoformat()
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM orders WHERE date(placed_at) = ? "
        "GROUP BY status", (today,),
    ).fetchall()
    paid = conn.execute(
        """SELECT COALESCE(SUM(total_paise),0) AS s FROM orders
           WHERE date(placed_at) = ? AND payment_status IN ('paid','captured')
             AND status != 'cancelled'""", (today,),
    ).fetchone()["s"]
    pending = conn.execute(
        """SELECT COALESCE(SUM(total_paise),0) AS s FROM orders
           WHERE date(placed_at) = ? AND payment_status = 'pending'
             AND status != 'cancelled'""", (today,),
    ).fetchone()["s"]
    recent = conn.execute(
        "SELECT * FROM orders ORDER BY id DESC LIMIT 20").fetchall()
    return {
        "date": today,
        "orders_today": sum(r["n"] for r in rows),
        "by_status": {r["status"]: r["n"] for r in rows},
        "paid_revenue_paise": paid,
        "paid_revenue_rupees": paid / 100,
        "pending_cash_paise": pending,
        "pending_cash_rupees": pending / 100,
        "recent_orders": [_order_dict(conn, r) for r in recent],
        "note": "Paid = mock/cash captured; Razorpay captured counts when configured.",
    }


# ----------------------------------------------------------- service requests
SERVICE_KINDS = {
    "water": "Water please",
    "waiter": "Call waiter",
    "clean": "Clean the table",
    "bill": "Bring the bill",
}


def create_service_request(conn, session_id, kind):
    """Silent service buttons from the order page (no shouting across cafe)."""
    if kind not in SERVICE_KINDS:
        raise OrderError("Unknown service request.")
    session = resolve_session(conn, session_id)
    if not session:
        raise OrderError("Session not found or closed. Please scan the table QR again.")
    # One open request of each kind per session — button mashing is one call.
    existing = conn.execute(
        """SELECT * FROM service_requests
           WHERE session_id = ? AND kind = ? AND status = 'open'""",
        (session["id"], kind)).fetchone()
    if existing:
        return _service_dict(conn, existing), False
    cur = conn.execute(
        """INSERT INTO service_requests (session_id, table_id, kind, created_at)
           VALUES (?, ?, ?, ?)""",
        (session["id"], session["table_id"], kind, _now()))
    conn.commit()
    row = conn.execute("SELECT * FROM service_requests WHERE id = ?",
                       (cur.lastrowid,)).fetchone()
    return _service_dict(conn, row), True


def _service_dict(conn, row):
    table = conn.execute("SELECT label FROM cafe_tables WHERE id = ?",
                         (row["table_id"],)).fetchone()
    d = dict(row)
    d["table_label"] = table["label"] if table else None
    d["label"] = SERVICE_KINDS.get(row["kind"], row["kind"])
    return d


def list_service_requests(conn, only_open=True):
    q = "SELECT * FROM service_requests"
    if only_open:
        q += " WHERE status = 'open'"
    q += " ORDER BY created_at ASC, id ASC"
    rows = conn.execute(q).fetchall()
    return {"requests": [_service_dict(conn, r) for r in rows],
            "count": len(rows)}


def resolve_service_request(conn, request_id):
    row = conn.execute("SELECT * FROM service_requests WHERE id = ?",
                       (request_id,)).fetchone()
    if not row:
        raise OrderNotFoundError("Service request not found.")
    if row["status"] != "open":
        raise OrderConflictError("This request is already resolved.")
    conn.execute(
        "UPDATE service_requests SET status = 'done', resolved_at = ? WHERE id = ?",
        (_now(), request_id))
    conn.commit()
    return _service_dict(conn, conn.execute(
        "SELECT * FROM service_requests WHERE id = ?", (request_id,)).fetchone())


# ------------------------------------------------------------------- counter
def counter_orders(conn):
    """Cashier view: cash-pending orders + today's cash collected total."""
    today = core.today().isoformat()
    pending = conn.execute(
        """SELECT * FROM orders WHERE payment_status = 'pending'
             AND status != 'cancelled' ORDER BY placed_at ASC, id ASC""").fetchall()
    cash_today = conn.execute(
        """SELECT COALESCE(SUM(amount_paise),0) AS s FROM payments
           WHERE method = 'cash' AND status = 'paid' AND date(paid_at) = ?""",
        (today,)).fetchone()["s"]
    paid_recent = conn.execute(
        """SELECT o.* FROM orders o JOIN payments p ON p.order_id = o.id
           WHERE p.method = 'cash' AND p.status = 'paid'
           ORDER BY p.paid_at DESC LIMIT 10""").fetchall()
    return {
        "date": today,
        "cash_pending_orders": [_order_dict(conn, r) for r in pending],
        "cash_pending_paise": sum(r["total_paise"] for r in pending),
        "cash_collected_today_paise": cash_today,
        "cash_collected_today_rupees": cash_today / 100,
        "recent_cash_paid": [_order_dict(conn, r) for r in paid_recent],
        "note": "Demo cash marking only — no real money moved.",
    }
