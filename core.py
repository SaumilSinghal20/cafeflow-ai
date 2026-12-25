"""CafeFlow AI core business logic.

Dependency-free: Python standard library + SQLite only.
All data in the demo is synthetic. WhatsApp sending is mocked (log rows only).
Coupon codes are created by the owner ONLY: every function that publishes an
offer, banner or campaign requires an explicit owner-entered coupon code and
raises CouponRequiredError without one. Nothing here invents a code.
"""
import hashlib
import re
import sqlite3
from datetime import date, datetime, timedelta

SLOT_CAPACITY_COVERS = 40      # max guests per time slot
SLOT_CAPACITY_TABLES = 12      # max reservations per time slot
TIME_SLOTS = [f"{h:02d}:00" for h in range(10, 23)]  # 10:00 .. 22:00


class CouponRequiredError(ValueError):
    """Raised when an offer/banner/campaign is published without an
    owner-entered coupon code. The system must never invent one."""


class SlotFullError(ValueError):
    pass


class RedemptionError(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    email TEXT,
    created_at TEXT NOT NULL,
    last_visit TEXT,
    visit_count INTEGER NOT NULL DEFAULT 0,
    total_spend INTEGER NOT NULL DEFAULT 0,
    consent_marketing INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    date TEXT NOT NULL,
    time TEXT NOT NULL,
    party_size INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed',
    confirmation_code TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    name TEXT,
    phone TEXT,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    discount_percent INTEGER NOT NULL,
    category TEXT NOT NULL DEFAULT 'everything',
    coupon_code TEXT NOT NULL UNIQUE,
    audience TEXT NOT NULL DEFAULT 'public',      -- public | inactive
    status TEXT NOT NULL DEFAULT 'published',     -- published | draft
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    per_customer_limit INTEGER NOT NULL DEFAULT 1,
    banner_prompt TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    offer_id INTEGER REFERENCES offers(id),
    inactive_days INTEGER NOT NULL,
    recipient_count INTEGER NOT NULL DEFAULT 0,
    channel TEXT NOT NULL DEFAULT 'whatsapp_mock',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaign_recipients (
    campaign_id INTEGER REFERENCES campaigns(id),
    customer_id INTEGER REFERENCES customers(id),
    PRIMARY KEY (campaign_id, customer_id)
);
CREATE TABLE IF NOT EXISTS redemptions (
    id INTEGER PRIMARY KEY,
    offer_id INTEGER REFERENCES offers(id),
    customer_id INTEGER REFERENCES customers(id),
    phone TEXT NOT NULL,
    redeemed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS message_log (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER,
    customer_id INTEGER,
    channel TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'mock_sent',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_customers_last_visit ON customers(last_visit);
CREATE INDEX IF NOT EXISTS idx_reservations_slot ON reservations(date, time);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);
"""


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def today():
    return date.today()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _require_owner_coupon(coupon_code):
    code = (coupon_code or "").strip().upper()
    if not code:
        raise CouponRequiredError(
            "Coupon code is required and must be created by the owner. "
            "The system never generates coupon codes automatically."
        )
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{2,23}", code):
        raise CouponRequiredError(
            "Coupon code must be 3-24 characters: letters, numbers, - or _."
        )
    return code


def upsert_customer(conn, name, phone, email=None):
    row = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO customers (name, phone, email, created_at) VALUES (?, ?, ?, ?)",
        (name, phone, email, today().isoformat()),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------- reservations
def create_reservation(conn, name, phone, res_date, res_time, party_size):
    name = (name or "").strip()
    phone = (phone or "").strip()
    if not name or not phone:
        raise ValueError("Name and phone are required.")
    if res_time not in TIME_SLOTS:
        raise ValueError(f"Time must be one of: {', '.join(TIME_SLOTS)}")
    try:
        d = date.fromisoformat(res_date)
    except (TypeError, ValueError):
        raise ValueError("Date must be YYYY-MM-DD.")
    if d < today():
        raise ValueError("Reservation date cannot be in the past.")
    party_size = int(party_size)
    if party_size < 1 or party_size > 20:
        raise ValueError("Party size must be between 1 and 20.")

    agg = conn.execute(
        """SELECT COUNT(*) AS tables, COALESCE(SUM(party_size),0) AS covers
           FROM reservations
           WHERE date = ? AND time = ? AND status = 'confirmed'""",
        (res_date, res_time),
    ).fetchone()
    if agg["tables"] >= SLOT_CAPACITY_TABLES or agg["covers"] + party_size > SLOT_CAPACITY_COVERS:
        raise SlotFullError(
            f"Sorry, the {res_time} slot on {res_date} is fully booked "
            f"({agg['covers']}/{SLOT_CAPACITY_COVERS} covers). Please pick another time."
        )

    customer_id = upsert_customer(conn, name, phone)
    seed = f"{phone}|{res_date}|{res_time}|{_now()}"
    code = "BB-" + hashlib.sha256(seed.encode()).hexdigest()[:6].upper()
    cur = conn.execute(
        """INSERT INTO reservations
           (customer_id, name, phone, date, time, party_size, confirmation_code, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (customer_id, name, phone, res_date, res_time, party_size, code, _now()),
    )
    conn.commit()
    return {"id": cur.lastrowid, "confirmation_code": code, "date": res_date,
            "time": res_time, "party_size": party_size, "status": "confirmed"}


def slot_availability(conn, res_date):
    rows = conn.execute(
        """SELECT time, COUNT(*) AS tables, COALESCE(SUM(party_size),0) AS covers
           FROM reservations WHERE date = ? AND status='confirmed' GROUP BY time""",
        (res_date,),
    ).fetchall()
    used = {r["time"]: r for r in rows}
    return [
        {"time": t,
         "covers_left": SLOT_CAPACITY_COVERS - (used[t]["covers"] if t in used else 0),
         "tables_left": SLOT_CAPACITY_TABLES - (used[t]["tables"] if t in used else 0)}
        for t in TIME_SLOTS
    ]


# ------------------------------------------------------------------- feedback
def add_feedback(conn, name, phone, rating, comment):
    rating = int(rating)
    if rating < 1 or rating > 5:
        raise ValueError("Rating must be between 1 and 5.")
    customer_id = upsert_customer(conn, name or "Guest", phone) if phone else None
    cur = conn.execute(
        "INSERT INTO feedback (customer_id, name, phone, rating, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (customer_id, name, phone, rating, comment, _now()),
    )
    conn.commit()
    return {"id": cur.lastrowid, "rating": rating}


# --------------------------------------------------------------------- offers
def offer_status(offer_row, on=None):
    on = on or today()
    if offer_row["status"] != "published":
        return offer_row["status"]
    if date.fromisoformat(offer_row["ends_on"]) < on:
        return "expired"
    if date.fromisoformat(offer_row["starts_on"]) > on:
        return "scheduled"
    return "live"


def list_public_offers(conn):
    rows = conn.execute(
        "SELECT * FROM offers WHERE audience='public' AND status='published' "
        "ORDER BY ends_on ASC"
    ).fetchall()
    out = []
    for r in rows:
        if offer_status(r) == "live":
            d = dict(r)
            d["live_status"] = "live"
            out.append(d)
    return out


def parse_offer_prompt(prompt):
    """Local rule-based parser (free, offline). Extracts discount, category,
    duration and vibe from an owner prompt. Never extracts/invents a coupon."""
    text = (prompt or "").strip()
    if not text:
        raise ValueError("Prompt is required.")
    m = re.search(r"(\d{1,2})\s*(?:%|percent)", text, re.I)
    discount = int(m.group(1)) if m else None
    if discount is None or discount < 1 or discount > 90:
        raise ValueError("Could not find a discount like '20% off' in the prompt.")

    categories = ["coffee", "coffees", "pizza", "burger", "burgers", "pasta",
                  "dessert", "desserts", "breakfast", "shakes", "mocktails",
                  "sandwiches", "everything", "entire menu", "all items"]
    category = "everything"
    low = text.lower()
    for c in categories:
        if c in low:
            category = "all coffees" if c in ("coffee", "coffees") else c
            break

    starts = today()
    if "weekend" in low:
        # coming Saturday .. Sunday (or today if already weekend)
        offset = (5 - starts.weekday()) % 7
        starts = starts + timedelta(days=offset)
        ends = starts + timedelta(days=1)
        duration = "This Weekend Only"
    elif "today" in low:
        ends = starts
        duration = "Today Only"
    elif "tomorrow" in low:
        starts = starts + timedelta(days=1)
        ends = starts
        duration = "Tomorrow Only"
    else:
        m2 = re.search(r"(\d+)\s*days?", low)
        days = int(m2.group(1)) if m2 else 7
        ends = starts + timedelta(days=days - 1)
        duration = f"Next {days} Days"

    vibe = ""
    for v in ["cozy", "monsoon", "festive", "summer", "winter", "birthday",
              "romantic", "student", "morning"]:
        if v in low:
            vibe = v
            break

    title = f"{discount}% OFF"
    subtitle = category.title() if category != "everything" else "Entire Menu"
    return {
        "discount_percent": discount,
        "category": category,
        "starts_on": starts.isoformat(),
        "ends_on": ends.isoformat(),
        "duration_label": duration,
        "vibe": vibe,
        "title": title,
        "subtitle": subtitle,
    }


def publish_banner_offer(conn, prompt, coupon_code, per_customer_limit=1):
    """Publish an AI-banner offer. Owner-entered coupon code is mandatory."""
    code = _require_owner_coupon(coupon_code)
    parsed = parse_offer_prompt(prompt)
    existing = conn.execute(
        "SELECT id FROM offers WHERE coupon_code = ?", (code,)).fetchone()
    if existing:
        raise CouponRequiredError(f"Coupon code {code} already exists. Choose another.")
    cur = conn.execute(
        """INSERT INTO offers
           (title, discount_percent, category, coupon_code, audience, status,
            starts_on, ends_on, per_customer_limit, banner_prompt, created_at)
           VALUES (?, ?, ?, ?, 'public', 'published', ?, ?, ?, ?, ?)""",
        (f"{parsed['title']} — {parsed['subtitle']}", parsed["discount_percent"],
         parsed["category"], code, parsed["starts_on"], parsed["ends_on"],
         int(per_customer_limit), prompt, _now()),
    )
    conn.commit()
    return {"id": cur.lastrowid, "coupon_code": code, **parsed}


# ------------------------------------------------------- inactive automation
def inactive_customers(conn, days, limit=100, offset=0):
    cutoff = (today() - timedelta(days=int(days))).isoformat()
    rows = conn.execute(
        """SELECT id, name, phone, last_visit, visit_count, total_spend
           FROM customers
           WHERE consent_marketing = 1 AND visit_count > 0
             AND last_visit IS NOT NULL AND last_visit <= ?
           ORDER BY last_visit ASC LIMIT ? OFFSET ?""",
        (cutoff, int(limit), int(offset)),
    ).fetchall()
    total = conn.execute(
        """SELECT COUNT(*) AS n FROM customers
           WHERE consent_marketing = 1 AND visit_count > 0
             AND last_visit IS NOT NULL AND last_visit <= ?""",
        (cutoff,),
    ).fetchone()["n"]
    return {"total": total, "days": int(days), "customers": [dict(r) for r in rows]}


def create_inactive_campaign(conn, name, inactive_days, coupon_code,
                             discount_percent, valid_days=14, max_recipients=500):
    """Segment inactive customers and 'send' a mock WhatsApp campaign.
    The coupon code must be created by the owner."""
    code = _require_owner_coupon(coupon_code)
    if conn.execute("SELECT id FROM offers WHERE coupon_code = ?", (code,)).fetchone():
        raise CouponRequiredError(f"Coupon code {code} already exists. Choose another.")
    segment = inactive_customers(conn, inactive_days, limit=max_recipients)
    starts = today()
    ends = starts + timedelta(days=int(valid_days) - 1)
    cur = conn.execute(
        """INSERT INTO offers
           (title, discount_percent, category, coupon_code, audience, status,
            starts_on, ends_on, per_customer_limit, created_at)
           VALUES (?, ?, 'everything', ?, 'inactive', 'published', ?, ?, 1, ?)""",
        (name, int(discount_percent), code, starts.isoformat(), ends.isoformat(), _now()),
    )
    offer_id = cur.lastrowid
    cur = conn.execute(
        """INSERT INTO campaigns (name, offer_id, inactive_days, recipient_count, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (name, offer_id, int(inactive_days), len(segment["customers"]), _now()),
    )
    campaign_id = cur.lastrowid
    for c in segment["customers"]:
        conn.execute(
            "INSERT OR IGNORE INTO campaign_recipients (campaign_id, customer_id) VALUES (?, ?)",
            (campaign_id, c["id"]),
        )
        body = (f"[MOCK WhatsApp] Hi {c['name'].split()[0]}, we miss you at Brew & Bean! "
                f"Use code {code} for {discount_percent}% off, valid till {ends.isoformat()}. "
                f"Reply STOP to opt out.")
        conn.execute(
            """INSERT INTO message_log (campaign_id, customer_id, channel, body, status, created_at)
               VALUES (?, ?, 'whatsapp_mock', ?, 'mock_sent', ?)""",
            (campaign_id, c["id"], body, _now()),
        )
    conn.commit()
    return {"campaign_id": campaign_id, "offer_id": offer_id, "coupon_code": code,
            "segment_total": segment["total"],
            "recipients_messaged_mock": len(segment["customers"]),
            "ends_on": ends.isoformat()}


def redeem_coupon(conn, coupon_code, phone):
    code = (coupon_code or "").strip().upper()
    phone = (phone or "").strip()
    if not code or not phone:
        raise RedemptionError("Coupon code and phone are required.")
    offer = conn.execute("SELECT * FROM offers WHERE coupon_code = ?", (code,)).fetchone()
    if not offer:
        raise RedemptionError("Invalid coupon code.")
    status = offer_status(offer)
    if status != "live":
        raise RedemptionError(f"This coupon is not active (status: {status}).")

    customer = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    if offer["audience"] == "inactive":
        eligible = False
        if customer:
            eligible = conn.execute(
                """SELECT 1 FROM campaign_recipients cr
                   JOIN campaigns c ON c.id = cr.campaign_id
                   WHERE c.offer_id = ? AND cr.customer_id = ?""",
                (offer["id"], customer["id"]),
            ).fetchone() is not None
        if not eligible:
            raise RedemptionError(
                "This is a private offer and this phone number is not on the eligible list.")

    used = conn.execute(
        "SELECT COUNT(*) AS n FROM redemptions WHERE offer_id = ? AND phone = ?",
        (offer["id"], phone),
    ).fetchone()["n"]
    if used >= offer["per_customer_limit"]:
        raise RedemptionError("This coupon has already been redeemed by this customer.")

    customer_id = customer["id"] if customer else upsert_customer(conn, "Guest", phone)
    conn.execute(
        "INSERT INTO redemptions (offer_id, customer_id, phone, redeemed_at) VALUES (?, ?, ?, ?)",
        (offer["id"], customer_id, phone, _now()),
    )
    conn.commit()
    return {"redeemed": True, "coupon_code": code,
            "discount_percent": offer["discount_percent"], "title": offer["title"]}


# ---------------------------------------------------------------- owner views
def owner_metrics(conn):
    t = today().isoformat()
    month_start = today().replace(day=1).isoformat()
    q = lambda sql, p=(): conn.execute(sql, p).fetchone()["n"]
    avg = conn.execute("SELECT AVG(rating) AS a FROM feedback").fetchone()["a"]
    return {
        "customers_total": q("SELECT COUNT(*) n FROM customers"),
        "reservations_today": q(
            "SELECT COUNT(*) n FROM reservations WHERE date = ? AND status='confirmed'", (t,)),
        "reservations_upcoming": q(
            "SELECT COUNT(*) n FROM reservations WHERE date >= ? AND status='confirmed'", (t,)),
        "avg_rating": round(avg, 2) if avg else None,
        "feedback_total": q("SELECT COUNT(*) n FROM feedback"),
        "repeat_customers": q("SELECT COUNT(*) n FROM customers WHERE visit_count > 1"),
        "new_customers_this_month": q(
            "SELECT COUNT(*) n FROM customers WHERE created_at >= ?", (month_start,)),
        "inactive_45_days": inactive_customers(conn, 45, limit=0)["total"],
        "live_offers": len(list_public_offers(conn)),
        "redemptions_total": q("SELECT COUNT(*) n FROM redemptions"),
    }


def recent_reservations(conn, n=5):
    rows = conn.execute(
        """SELECT id, name, phone, date, time, party_size, status, confirmation_code
           FROM reservations ORDER BY created_at DESC, id DESC LIMIT ?""",
        (int(n),),
    ).fetchall()
    return [dict(r) for r in rows]


def recent_feedback(conn, n=20, only_today=False):
    if only_today:
        rows = conn.execute(
            """SELECT id, name, rating, comment, created_at FROM feedback
               WHERE date(created_at) = ? ORDER BY id DESC LIMIT ?""",
            (today().isoformat(), int(n)),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, name, rating, comment, created_at FROM feedback ORDER BY id DESC LIMIT ?",
            (int(n),),
        ).fetchall()
    return [dict(r) for r in rows]


def top_offer_redemptions(conn, n=5):
    rows = conn.execute(
        """SELECT o.coupon_code, o.title, COUNT(r.id) AS redemptions
           FROM offers o LEFT JOIN redemptions r ON r.offer_id = o.id
           GROUP BY o.id ORDER BY redemptions DESC, o.id ASC LIMIT ?""",
        (int(n),),
    ).fetchall()
    return [dict(r) for r in rows]


def repeat_vs_new_this_month(conn):
    month_start = today().replace(day=1).isoformat()
    new = conn.execute(
        "SELECT COUNT(*) n FROM customers WHERE created_at >= ?", (month_start,)
    ).fetchone()["n"]
    repeat = conn.execute(
        """SELECT COUNT(*) n FROM customers
           WHERE visit_count > 1 AND last_visit >= ?""", (month_start,)
    ).fetchone()["n"]
    return {"month_start": month_start, "new_customers": new, "repeat_customers_active": repeat}


# ------------------------------------------------------------- owner AI prompt
def answer_owner_query(conn, query):
    """Local intent parser over read-only queries. No arbitrary SQL/code.
    Returns the intent, a human-readable description of the query that ran,
    a plain-language answer and result rows."""
    text = (query or "").strip().lower()
    if not text:
        raise ValueError("Type a question, e.g. 'recent 5 reservations'.")

    m = re.search(r"recent\s+(\d+)\s+reservations?", text) or \
        re.search(r"last\s+(\d+)\s+reservations?", text)
    if m or ("reservation" in text and ("recent" in text or "latest" in text)):
        n = int(m.group(1)) if m else 5
        rows = recent_reservations(conn, n)
        return {"intent": "recent_reservations",
                "query_ran": f"SELECT ... FROM reservations ORDER BY created_at DESC LIMIT {n}",
                "answer": f"Here are the {len(rows)} most recent reservations.",
                "rows": rows}

    m = re.search(r"(?:not visited|inactive|haven'?t (?:come|visited)|no visit).*?(\d+)\s*days?", text) or \
        re.search(r"(\d+)\s*days?.*?(?:inactive|not visited)", text)
    if m or "inactive" in text or "not visited" in text or "hasn't come" in text or "hasnt come" in text:
        days = int(m.group(1)) if m else 45
        seg = inactive_customers(conn, days, limit=20)
        return {"intent": "inactive_customers",
                "query_ran": f"SELECT ... FROM customers WHERE last_visit <= today-{days}d "
                             f"AND consent_marketing=1 (total={seg['total']})",
                "answer": f"{seg['total']} customers have not visited in {days}+ days. "
                          f"Showing the 20 longest-inactive.",
                "rows": seg["customers"]}

    if "feedback" in text or "rating" in text or "review" in text:
        only_today = "today" in text
        rows = recent_feedback(conn, 20, only_today=only_today)
        avg_row = conn.execute(
            "SELECT AVG(rating) a, COUNT(*) n FROM feedback" +
            (" WHERE date(created_at) = ?" if only_today else ""),
            (today().isoformat(),) if only_today else (),
        ).fetchone()
        avg = round(avg_row["a"], 2) if avg_row["a"] else None
        scope = "today" if only_today else "overall"
        return {"intent": "feedback",
                "query_ran": f"SELECT AVG(rating), COUNT(*) FROM feedback ({scope}) + latest 20",
                "answer": f"Average rating {scope}: {avg} from {avg_row['n']} feedback entries.",
                "rows": rows}

    if "repeat" in text or ("new" in text and "customer" in text):
        data = repeat_vs_new_this_month(conn)
        return {"intent": "repeat_vs_new",
                "query_ran": "customers created this month vs repeat customers active this month",
                "answer": (f"This month: {data['new_customers']} new customers and "
                           f"{data['repeat_customers_active']} repeat customers visited."),
                "rows": [data]}

    if "redemption" in text or "coupon" in text or "offer" in text:
        rows = top_offer_redemptions(conn, 5)
        return {"intent": "top_offer_redemptions",
                "query_ran": "SELECT coupon_code, COUNT(redemptions) FROM offers LEFT JOIN redemptions GROUP BY offer",
                "answer": "Top offers by redemptions (owner-created coupon codes only).",
                "rows": rows}

    return {"intent": "help", "query_ran": "no query ran",
            "answer": ("I can answer: 'recent 5 reservations', 'who has not visited in 45 days', "
                       "'today's feedback', 'average rating', 'repeat vs new customers this month', "
                       "'top offer redemptions'."),
            "rows": []}


# ------------------------------------------------------------------ chat widget
MENU = [
    {"item": "Taj Spanish Iced Latte", "price": 320, "category": "Signature", "img": "/img/iced-latte.jpg",
     "desc": "Our signature. Double espresso over condensed milk and silky cold milk, poured slow over clear ice.",
     "veg": True, "tag": "Signature"},
    {"item": "Vietnamese Cold Brew", "price": 340, "category": "Signature", "img": "/img/iced-latte.jpg",
     "desc": "18-hour cold brew, condensed milk, a whisper of cocoa. Strong, sweet, unhurried.",
     "veg": True, "tag": "Bestseller"},
    {"item": "Basque Cheesecake", "price": 360, "category": "Signature", "img": "/img/brownie.jpg",
     "desc": "Burnt top, molten centre, barely sweet. Baked in small batches every morning.",
     "veg": True, "tag": "Chef's pick"},
    {"item": "Cappuccino", "price": 240, "category": "Coffee", "img": "/img/cappuccino.jpg",
     "desc": "Classic thirds — espresso, steamed milk, airy foam, dusted cocoa.", "veg": True, "tag": ""},
    {"item": "Cafe Latte", "price": 260, "category": "Coffee", "img": "/img/barista.jpg",
     "desc": "Double shot under velvet milk, poured as rosetta art. Oat milk on request.", "veg": True, "tag": ""},
    {"item": "Hot Spanish Latte", "price": 300, "category": "Coffee", "img": "/img/cappuccino.jpg",
     "desc": "The warm twin of our signature — condensed milk, espresso, steamed milk.", "veg": True, "tag": "New"},
    {"item": "Masala Chai", "price": 220, "category": "Coffee", "img": "/img/chai.jpg",
     "desc": "Assam leaves simmered with ginger, cardamom, cinnamon and star anise.", "veg": True, "tag": ""},
    {"item": "Iced Brown Sugar Latte", "price": 340, "category": "Cold & Matcha", "img": "/img/iced-latte.jpg",
     "desc": "Brown-sugar espresso, cold milk, salted cold foam cap.", "veg": True, "tag": "Bestseller"},
    {"item": "Strawberry Matcha", "price": 360, "category": "Cold & Matcha", "img": "/img/matcha.jpg",
     "desc": "Ceremonial matcha over strawberry milk. Green, pink, very photogenic.", "veg": True, "tag": "New"},
    {"item": "Dirty Matcha", "price": 380, "category": "Cold & Matcha", "img": "/img/matcha.jpg",
     "desc": "Matcha latte with a double espresso shot pulled through it.", "veg": True, "tag": ""},
    {"item": "Cold Brew Tonic", "price": 320, "category": "Cold & Matcha", "img": "/img/iced-latte.jpg",
     "desc": "Cold brew over tonic, orange peel, lots of ice. Bright and bitter in the best way.",
     "veg": True, "tag": ""},
    {"item": "Butter Croissant", "price": 240, "category": "Bakes & Desserts", "img": "/img/croissant.jpg",
     "desc": "Laminated over two days, baked at dawn. Shatteringly flaky.", "veg": True, "tag": "Bestseller"},
    {"item": "Tiramisu", "price": 380, "category": "Bakes & Desserts", "img": "/img/brownie.jpg",
     "desc": "Espresso-soaked savoiardi, mascarpone clouds, cocoa snowfall.", "veg": True, "tag": ""},
    {"item": "Brownie with Ice Cream", "price": 320, "category": "Bakes & Desserts", "img": "/img/brownie.jpg",
     "desc": "Warm dark-chocolate brownie, vanilla scoop, chocolate pour.", "veg": True, "tag": ""},
    {"item": "Avocado Toast", "price": 380, "category": "All-Day Kitchen", "img": "/img/sandwich.jpg",
     "desc": "Sourdough, smashed avocado, chilli crunch, seeds, lemon.", "veg": True, "tag": ""},
    {"item": "Grilled Sandwich", "price": 300, "category": "All-Day Kitchen", "img": "/img/sandwich.jpg",
     "desc": "Three-cheese pull, herbed butter, house slaw on the side.", "veg": True, "tag": ""},
    {"item": "Pesto Pasta", "price": 420, "category": "All-Day Kitchen", "img": "/img/pasta.jpg",
     "desc": "Basil pesto, blistered cherry tomatoes, parmesan snow.", "veg": True, "tag": "Chef's pick"},
    {"item": "Alfredo Pasta", "price": 420, "category": "All-Day Kitchen", "img": "/img/pasta.jpg",
     "desc": "Silky white sauce, exotic vegetables, garlic bread crisp.", "veg": True, "tag": ""},
]

CAFE_INFO = {
    "name": "Brew & Bean",
    "city": "Agra (fictional demo cafe)",
    "address": "12, Fatehabad Road, Tajganj, Agra — demo address",
    "timings": "10:00 AM – 11:00 PM, all days",
    "phone": "+91 90000 00000 (demo)",
}


def chat_reply(conn, message):
    text = (message or "").lower()
    offers = list_public_offers(conn)
    if any(w in text for w in ["human", "person", "call", "manager", "complaint"]):
        return ("I'll connect you to our team. Please call us or leave your number in the "
                "feedback form and we will call you back. (Demo: human handoff is simulated.)")
    if any(w in text for w in ["menu", "price", "coffee", "eat", "food"]):
        items = ", ".join(f"{m['item']} ₹{m['price']}" for m in MENU[:5])
        return f"Popular right now: {items}. The full menu is on this page above."
    if any(w in text for w in ["time", "open", "close", "timing", "hours"]):
        return f"We are open {CAFE_INFO['timings']}."
    if any(w in text for w in ["where", "location", "address", "reach", "map"]):
        return f"We are at {CAFE_INFO['address']}."
    if any(w in text for w in ["reserve", "book", "table", "booking"]):
        return ("You can reserve a table right here — use the Reserve a Table form on this "
                "page and you'll get a confirmation code instantly.")
    if any(w in text for w in ["offer", "discount", "coupon", "deal"]):
        if offers:
            o = offers[0]
            return (f"Current offer: {o['title']} with code {o['coupon_code']}, "
                    f"valid till {o['ends_on']}.")
        return "No live offers right now — check back soon."
    if "wifi" in text or "wi-fi" in text:
        return "Yes, free Wi-Fi for guests. Ask our staff for the password."
    if "parking" in text:
        return "Two-wheeler parking is available outside; car parking is at the nearby public lot."
    return ("I can help with menu, timings, location, table reservations and offers. "
            "Type 'human' if you'd like to talk to our team.")
