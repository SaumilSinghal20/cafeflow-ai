"""CafeFlow AI core business logic.

Dependency-free: Python standard library + SQLite only.
All data in the demo is synthetic. WhatsApp sending is mocked (log rows only).
Coupon codes are created by the owner ONLY: every function that publishes an
offer, banner or campaign requires an explicit owner-entered coupon code and
raises CouponRequiredError without one. Nothing here invents a code.
"""
import hashlib
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import messaging

CAFE_TZ = ZoneInfo("Asia/Kolkata")  # cafe local time; server may run UTC (Render Oregon)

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


class ReservationLimitError(ValueError):
    """Per-phone active-reservation limit hit (anti-prank) -> HTTP 409."""


class DepositRequiredError(ValueError):
    """Free tier not allowed: large party / flagged customer / peak rule.
    Carries deposit_amount_paise for the API layer -> HTTP 402."""
    def __init__(self, message, deposit_amount_paise=30000):
        super().__init__(message)
        self.deposit_amount_paise = deposit_amount_paise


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
    consent_marketing INTEGER NOT NULL DEFAULT 1,
    no_show_count INTEGER NOT NULL DEFAULT 0,
    prank_flag INTEGER NOT NULL DEFAULT 0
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
    created_at TEXT NOT NULL,
    hold_expires_at TEXT,
    confirm_code TEXT,
    source_ip TEXT,
    table_code TEXT,
    token_amount_paise INTEGER NOT NULL DEFAULT 0,
    token_status TEXT NOT NULL DEFAULT 'none',
    token_payment_id TEXT,
    checkin_pin_hash TEXT,
    checkin_pin_salt TEXT,
    checkin_status TEXT NOT NULL DEFAULT 'none',
    checked_in_at TEXT,
    checked_in_by TEXT,
    checkin_attempts INTEGER NOT NULL DEFAULT 0,
    checkin_locked_until TEXT,
    token_credit_order_id INTEGER,
    original_table_code TEXT,
    reallocated_at TEXT,
    reallocated_by TEXT,
    late_minutes INTEGER,
    waitlisted_at TEXT
);
CREATE TABLE IF NOT EXISTS reservation_reallocations (
    id INTEGER PRIMARY KEY,
    reservation_id INTEGER NOT NULL REFERENCES reservations(id),
    action TEXT NOT NULL,              -- allotted | waitlisted
    original_table_code TEXT,
    new_table_code TEXT,
    staff_username TEXT NOT NULL,
    late_minutes INTEGER NOT NULL DEFAULT 0,
    token_credit_paise INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cafe_settings (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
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
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS welcome_coupons (
    id INTEGER PRIMARY KEY,
    phone TEXT NOT NULL UNIQUE,
    customer_id INTEGER REFERENCES customers(id),
    code TEXT NOT NULL UNIQUE,
    percent INTEGER NOT NULL DEFAULT 15,
    cap_paise INTEGER NOT NULL DEFAULT 15000,
    status TEXT NOT NULL DEFAULT 'issued',  -- issued|reserved|used
    issued_at TEXT NOT NULL,
    used_at TEXT,
    order_id INTEGER,
    checkout_id INTEGER
);
CREATE TABLE IF NOT EXISTS checkout_payments (
    id INTEGER PRIMARY KEY,
    purpose TEXT NOT NULL,  -- reservation_token|qr_order|combined
    reservation_id INTEGER REFERENCES reservations(id),
    order_id INTEGER,
    phone TEXT NOT NULL,
    token_amount_paise INTEGER NOT NULL DEFAULT 0,
    food_amount_paise INTEGER NOT NULL DEFAULT 0,
    amount_paise INTEGER NOT NULL,
    refund_amount_paise INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'created',
    -- created|authorized|captured|failed|refunded|partially_refunded|expired
    provider TEXT NOT NULL DEFAULT 'mock',
    method TEXT,
    gateway_order_id TEXT,
    gateway_payment_id TEXT,
    coupon_code TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE TABLE IF NOT EXISTS token_refunds (
    id INTEGER PRIMARY KEY,
    reservation_id INTEGER NOT NULL REFERENCES reservations(id),
    amount_paise INTEGER NOT NULL,
    reason TEXT NOT NULL,
    staff_username TEXT NOT NULL,
    staff_role TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'mock',
    mock INTEGER NOT NULL DEFAULT 1,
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
    # Additive migrations for DBs created before these columns existed.
    for table, col, ddl in [
        ("customers", "no_show_count", "INTEGER NOT NULL DEFAULT 0"),
        ("customers", "prank_flag", "INTEGER NOT NULL DEFAULT 0"),
        ("reservations", "hold_expires_at", "TEXT"),
        ("reservations", "confirm_code", "TEXT"),
        ("reservations", "source_ip", "TEXT"),
        ("reservations", "table_code", "TEXT"),
        ("reservations", "token_amount_paise", "INTEGER NOT NULL DEFAULT 0"),
        ("reservations", "token_status", "TEXT NOT NULL DEFAULT 'none'"),
        ("reservations", "token_payment_id", "TEXT"),
        ("reservations", "checkin_pin_hash", "TEXT"),
        ("reservations", "checkin_pin_salt", "TEXT"),
        ("reservations", "checkin_status", "TEXT NOT NULL DEFAULT 'none'"),
        ("reservations", "checked_in_at", "TEXT"),
        ("reservations", "checked_in_by", "TEXT"),
        ("reservations", "checkin_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("reservations", "checkin_locked_until", "TEXT"),
        ("reservations", "token_credit_order_id", "INTEGER"),
        ("reservations", "original_table_code", "TEXT"),
        ("reservations", "reallocated_at", "TEXT"),
        ("reservations", "reallocated_by", "TEXT"),
        ("reservations", "late_minutes", "INTEGER"),
        ("reservations", "waitlisted_at", "TEXT"),
        ("message_log", "detail", "TEXT NOT NULL DEFAULT ''"),
    ]:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    # Race-safe seat lock: one active reservation per table+slot, enforced
    # by the DB itself (two simultaneous checkouts cannot both win).
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_reservation_table_slot_active "
            "ON reservations(date, time, table_code) "
            "WHERE table_code IS NOT NULL AND status IN ('confirmed','hold')")
    except Exception:
        pass  # legacy DB with duplicates: app-level check still applies
    conn.commit()


def today():
    return datetime.now(CAFE_TZ).date()


def cafe_now():
    return datetime.now(CAFE_TZ)


BOOKING_WINDOW_DAYS = 7
TOKEN_DEFAULTS = {"token_small_paise": "30000", "token_large_paise": "50000",
                  "token_late_policy": "kept",  # kept | credit
                  "welcome_enabled": "1", "welcome_percent": "15",
                  "welcome_cap_paise": "15000"}


def get_setting(conn, key):
    try:
        row = conn.execute("SELECT value FROM cafe_settings WHERE key=?",
                           (key,)).fetchone()
    except Exception:
        row = None
    return row["value"] if row else TOKEN_DEFAULTS.get(key)


def set_setting(conn, key, value):
    conn.execute("INSERT INTO cafe_settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))
    conn.commit()


def token_amount_for(conn, party_size):
    key = "token_small_paise" if int(party_size) <= 4 else "token_large_paise"
    return int(get_setting(conn, key))


def welcome_settings(conn):
    return {"welcome_enabled": str(get_setting(conn, "welcome_enabled")) == "1",
            "welcome_percent": int(get_setting(conn, "welcome_percent")),
            "welcome_cap_paise": int(get_setting(conn, "welcome_cap_paise"))}


def issue_welcome_coupon(conn, customer_id, phone):
    """One-time welcome coupon on FIRST verified registration, once per
    phone ever. System-generated code is allowed ONLY here; owner offers
    still require owner-set codes. Returns dict or None."""
    if not welcome_settings(conn)["welcome_enabled"]:
        return None
    existing = conn.execute("SELECT * FROM welcome_coupons WHERE phone=?",
                            (phone,)).fetchone()
    if existing:
        return dict(existing)
    s = welcome_settings(conn)
    for _ in range(20):
        code = "WELCOME-" + secrets.token_hex(3).upper()
        try:
            conn.execute(
                "INSERT INTO welcome_coupons(phone,customer_id,code,percent,"
                "cap_paise,status,issued_at) VALUES(?,?,?,?,?,'issued',?)",
                (phone, customer_id, code, s["welcome_percent"],
                 s["welcome_cap_paise"], _now()))
            conn.commit()
            break
        except Exception:
            conn.rollback()
            existing = conn.execute(
                "SELECT * FROM welcome_coupons WHERE phone=?",
                (phone,)).fetchone()
            if existing:
                return dict(existing)
    row = conn.execute("SELECT * FROM welcome_coupons WHERE phone=?",
                       (phone,)).fetchone()
    return dict(row) if row else None


def welcome_coupon_for(conn, phone):
    try:
        row = conn.execute("SELECT * FROM welcome_coupons WHERE phone=?",
                           (phone,)).fetchone()
    except Exception:
        return None
    if not row:
        return None
    d = dict(row)
    return {"code": d["code"], "percent": d["percent"],
            "cap_paise": d["cap_paise"], "status": d["status"],
            "issued_at": d["issued_at"], "used_at": d["used_at"]}


def _now():
    return cafe_now().replace(tzinfo=None).isoformat(timespec="seconds")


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
# Anti-prank defence in depth (see FLASK_BACKEND.md):
#  - per-phone: max 1 active reservation per phone per day
#  - free-tier party cap + large-party cap per slot (deposit escalation)
#  - hold-and-confirm: free booking starts as a 10-min HOLD, confirmed with a
#    code sent to the phone (demo: mock log; production: WhatsApp/SMS OTP);
#    unconfirmed holds expire and release capacity
#  - walk-in buffer: free bookings cannot take the last slice of a slot
#  - reputation: no-show/prank flag -> deposit required for future bookings
FREE_PARTY_CAP = 6               # >6 guests: token deposit / owner approval
WALKIN_BUFFER_FRACTION = 0.20    # last 20% of slot kept for walk-ins/token
HOLD_MINUTES = 10
LARGE_PARTY = 5                  # party >= 5 counts as large
LARGE_PARTY_CAP_PER_SLOT = 2


def expire_stale_holds(conn):
    """Release capacity: holds past expiry become 'expired'. Lazy (on read/
    write paths) so no background job is needed at demo scale."""
    cur = conn.execute(
        """UPDATE reservations SET status = 'expired'
           WHERE status = 'hold' AND hold_expires_at IS NOT NULL
             AND hold_expires_at < ?""",
        (_now(),),
    )
    n = cur.rowcount
    # Checkout session expiry: unpaid combined checkout releases the seat,
    # cancels the scheduled pre-order and frees a reserved welcome coupon.
    try:
        stale = conn.execute(
            """SELECT cp.id, cp.order_id FROM checkout_payments cp
               JOIN reservations r ON r.id = cp.reservation_id
               WHERE cp.status IN ('created','authorized')
                 AND r.status = 'expired'""").fetchall()
        for cp in stale:
            conn.execute("UPDATE checkout_payments SET status='expired' "
                         "WHERE id=?", (cp["id"],))
            if cp["order_id"]:
                conn.execute(
                    "UPDATE orders SET status='cancelled', "
                    "payment_status='failed', cancelled_at=? "
                    "WHERE id=? AND status='scheduled'", (_now(), cp["order_id"]))
                conn.execute(
                    "UPDATE payments SET status='failed' WHERE order_id=? "
                    "AND status IN ('created','pending')", (cp["order_id"],))
            conn.execute(
                "UPDATE welcome_coupons SET status='issued', checkout_id=NULL "
                "WHERE checkout_id=? AND status='reserved'", (cp["id"],))
        if stale:
            conn.commit()
    except Exception:
        conn.rollback()
    if n:
        conn.commit()
    return n


def _active_slot_usage(conn, res_date, res_time):
    return conn.execute(
        """SELECT COUNT(*) AS tables, COALESCE(SUM(party_size),0) AS covers,
                  COALESCE(SUM(CASE WHEN party_size >= ? THEN 1 ELSE 0 END),0)
                      AS large_parties
           FROM reservations
           WHERE date = ? AND time = ? AND status IN ('confirmed','hold')""",
        (LARGE_PARTY, res_date, res_time),
    ).fetchone()


TABLE_CODES = ["W1","W2","W3","C1","C2","S1","S2","S3","G1","B1","B2","B3"]


def create_reservation(conn, name, phone, res_date, res_time, party_size,
                       source_ip=None, hold_minutes=0, free_party_cap=None,
                       walkin_buffer_fraction=0.0, deposit_paid=False,
                       table_code=None, token_amount_paise=0,
                       messaging_settings=None, notify=True, token_checkout=False,
                       expose_demo_code=False):
    """Create a reservation. Defaults preserve the original demo behaviour
    (instant confirm, full capacity); the Flask API passes the anti-prank
    policy (hold_minutes=10, free_party_cap=6, walkin_buffer_fraction=0.20).
    """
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
    if d > today() + timedelta(days=BOOKING_WINDOW_DAYS):
        raise ValueError("Bookings open 7 days ahead. Please pick a date "
                         "within the next 7 days.")
    if d == today() and res_time <= cafe_now().strftime("%H:%M"):
        raise ValueError("That time has already passed today. Please pick a later slot.")
    table_code = (table_code or "").strip().upper() or None
    if table_code and table_code not in TABLE_CODES:
        raise ValueError("Unknown table. Please pick a table on the floor plan.")
    party_size = int(party_size)
    if party_size < 1 or party_size > 20:
        raise ValueError("Party size must be between 1 and 20.")

    expire_stale_holds(conn)

    # Per-phone limit: one active reservation per phone per day, any slot.
    clash = conn.execute(
        """SELECT id, time FROM reservations
           WHERE phone = ? AND date = ? AND status IN ('confirmed','hold')""",
        (phone, res_date),
    ).fetchone()
    if clash:
        raise ReservationLimitError(
            f"This phone number already has a reservation on {res_date} "
            f"at {clash['time']}. One active reservation per phone per day; "
            f"call the cafe to change it.")

    # Reputation + party-size deposit escalation (free tier guardrails).
    customer_row = conn.execute(
        "SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    flagged = bool(customer_row and (customer_row["prank_flag"]
                                     or (customer_row["no_show_count"] or 0) >= 2))
    if flagged and not deposit_paid and not token_checkout:
        raise DepositRequiredError(
            "A refundable token deposit is required for this phone number "
            "due to previous no-shows. It is adjusted in your final bill.")
    if free_party_cap and party_size > free_party_cap and not deposit_paid and not token_checkout:
        raise DepositRequiredError(
            f"Parties above {free_party_cap} guests need a refundable token "
            f"deposit (adjusted in your bill) or owner approval. "
            f"Please call the cafe or pay the token to confirm.",
            deposit_amount_paise=50000)

    if table_code:
        taken = conn.execute(
            """SELECT id FROM reservations WHERE date = ? AND time = ?
               AND table_code = ? AND status IN ('confirmed','hold')""",
            (res_date, res_time, table_code)).fetchone()
        if taken:
            raise SlotFullError(
                f"Table {table_code} is already reserved at {res_time} on "
                f"{res_date}. Please pick another time or table.")
    agg = _active_slot_usage(conn, res_date, res_time)
    # Walk-in buffer: free bookings may use at most (1-buffer) of the slot;
    # the rest stays for walk-ins / deposit-paid / owner-entered bookings.
    cover_cap = SLOT_CAPACITY_COVERS
    table_cap = SLOT_CAPACITY_TABLES
    if walkin_buffer_fraction and not deposit_paid and not token_checkout:
        cover_cap = int(SLOT_CAPACITY_COVERS * (1 - walkin_buffer_fraction))
        table_cap = int(SLOT_CAPACITY_TABLES * (1 - walkin_buffer_fraction))
    if agg["tables"] >= table_cap or agg["covers"] + party_size > cover_cap:
        raise SlotFullError(
            f"Sorry, the {res_time} slot on {res_date} is fully booked "
            f"({agg['covers']}/{SLOT_CAPACITY_COVERS} covers). Please pick another time.")
    if party_size >= LARGE_PARTY and agg["large_parties"] >= LARGE_PARTY_CAP_PER_SLOT:
        raise SlotFullError(
            f"Large-party tables for {res_time} on {res_date} are taken. "
            f"Please pick another time or call the cafe.")

    customer_id = upsert_customer(conn, name, phone)
    seed = f"{phone}|{res_date}|{res_time}|{_now()}|{__import__('secrets').token_hex(6)}"
    code = "BB-" + hashlib.sha256(seed.encode()).hexdigest()[:6].upper()
    token_amount_paise = int(token_amount_paise or 0)
    token_status = "none"
    if token_amount_paise > 0:
        token_status = "paid" if deposit_paid else "pending"
        if not deposit_paid and not hold_minutes:
            hold_minutes = HOLD_MINUTES  # hold table while token is paid
    status = "hold" if hold_minutes else "confirmed"
    hold_expires = None
    confirm_code = None
    if hold_minutes:
        hold_expires = (cafe_now().replace(tzinfo=None) + timedelta(minutes=hold_minutes)) \
            .isoformat(timespec="seconds")
        confirm_code = str(int(hashlib.sha256((seed + "confirm").encode())
                               .hexdigest()[:8], 16) % 900000 + 100000)
    try:
        cur = conn.execute(
        """INSERT INTO reservations
           (customer_id, name, phone, date, time, party_size, status,
            confirmation_code, created_at, hold_expires_at, confirm_code, source_ip,
            table_code, token_amount_paise, token_status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (customer_id, name, phone, res_date, res_time, party_size, status,
         code, _now(), hold_expires, confirm_code, source_ip, table_code,
         token_amount_paise, token_status),
        )
    except Exception as e:
        conn.rollback()
        if 'UNIQUE' in str(e) or 'unique' in str(e):
            raise SlotFullError(
                f"Table {table_code} was just taken for {res_time} on "
                f"{res_date}. Please pick another time or table.")
        raise
    checkin_pin = None
    if token_status == "paid":
        checkin_pin = _issue_checkin_pin(conn, cur.lastrowid)
    if notify and hold_minutes and token_status == "pending":
        messaging.send_message(
            conn, phone,
            f"Brew & Bean: table {table_code or ''} held for {res_date} "
            f"{res_time}. Pay the ₹{token_amount_paise // 100} token within "
            f"{hold_minutes} minutes to confirm booking {code}; token is "
            f"adjusted in your bill.",
            customer_id=customer_id, settings=messaging_settings,
            kind="booking")
    elif notify and hold_minutes:
        messaging.send_message(
            conn, phone,
            f"Brew & Bean: your table hold code is {confirm_code}. "
            f"Confirm within {hold_minutes} minutes or the hold expires.",
            customer_id=customer_id, settings=messaging_settings,
            kind="booking")
    elif notify:
        # Booking confirmation (mock log / Twilio sandbox / Meta cloud).
        messaging.send_message(
            conn, phone,
            f"Brew & Bean: booking {code} confirmed for {res_date} at "
            f"{res_time}, table {table_code or 'assigned on arrival'}, "
            f"{party_size} guest(s). Show this code at the counter.",
            customer_id=customer_id, settings=messaging_settings,
            kind="booking")
    conn.commit()
    result = {"id": cur.lastrowid, "confirmation_code": code, "date": res_date,
              "time": res_time, "party_size": party_size, "status": status,
              "table_code": table_code,
              "token_amount_paise": token_amount_paise,
              "token_status": token_status,
              "token_required": token_status == "pending"}
    if checkin_pin:
        row = conn.execute("SELECT * FROM reservations WHERE id=?",
                           (cur.lastrowid,)).fetchone()
        result.update(_checkin_payload(row, checkin_pin))
    if hold_minutes:
        result["hold_expires_at"] = hold_expires
        if expose_demo_code:
            # Explicit demo mode only: in production the code travels by
            # WhatsApp/SMS and is never returned to the booking caller.
            result["demo_confirm_code"] = confirm_code
        result["confirm_within_minutes"] = hold_minutes
    return result


# ------------------------------------------------------- verified check-in
# Paid token -> secret one-time PIN (hashed at rest, shown once to the
# customer). Staff verify booking ref/phone + PIN at arrival; only then is
# the token locked as bill credit for that table+phone. Sitting at the
# table without the PIN earns no deduction. PIN dies on check-in.
CHECKIN_GRACE_MINUTES = 30      # late arrival window after slot time
CHECKIN_MAX_ATTEMPTS = 5        # wrong PINs before lockout
CHECKIN_LOCKOUT_MINUTES = 15


class CheckinError(ValueError):
    """Check-in refused (wrong/reused PIN, expired, locked) -> HTTP 400/409."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _hash_pin(salt, pin):
    return hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()


def _issue_checkin_pin(conn, reservation_id):
    """Generate a fresh 6-digit PIN, store only salt+hash, return plaintext
    once. Caller commits."""
    pin = f"{secrets.randbelow(900000) + 100000}"
    salt = secrets.token_hex(8)
    conn.execute(
        """UPDATE reservations SET checkin_pin_hash=?, checkin_pin_salt=?,
           checkin_status='awaiting', checkin_attempts=0,
           checkin_locked_until=NULL WHERE id=?""",
        (_hash_pin(salt, pin), salt, reservation_id))
    return pin


def _checkin_payload(row, pin=None):
    d = {"checkin_status": row["checkin_status"] if "checkin_status" in row.keys() else "none",
         "booking_reference": row["confirmation_code"],
         "token_credit_paise": row["token_amount_paise"]}
    if pin:
        d["checkin_pin"] = pin
        # QR-ready string: a QR of this carries ref+PIN; staff can also type both.
        d["checkin_code"] = f"CAFEFLOW:{row['confirmation_code']}:{pin}"
        d["checkin_instructions"] = (
            "Show this PIN at the counter when you arrive. Staff check you "
            "in and your token is deducted from the bill. Keep it private "
            "— anyone with the PIN can claim the table.")
    return d



def pay_reservation_token(conn, reservation_id, payment_id=None):
    """Token paid -> hold confirms. Mock or Razorpay-verified upstream."""
    expire_stale_holds(conn)
    row = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (reservation_id,)).fetchone()
    if not row:
        raise ValueError("Reservation not found.")
    if row["token_status"] == "paid" and row["status"] == "confirmed":
        # PIN is hashed at rest and shown once; a retry cannot re-show it.
        return {"id": row["id"], "status": "confirmed",
                "confirmation_code": row["confirmation_code"],
                "token_status": "paid",
                "token_amount_paise": row["token_amount_paise"],
                "checkin_status": row["checkin_status"],
                "checkin_pin_already_issued": bool(row["checkin_pin_hash"])}
    if row["status"] != "hold" or row["token_status"] != "pending":
        raise ValueError("This reservation is not awaiting a token payment "
                         "(the hold may have expired). Please book again.")
    if payment_id and conn.execute(
            "SELECT 1 FROM reservations WHERE token_payment_id=? AND id<>?",
            (payment_id, reservation_id)).fetchone():
        raise ValueError(
            "This payment has already confirmed another booking. "
            "One payment confirms one booking.")
    conn.execute("""UPDATE reservations SET status='confirmed',
                    token_status='paid', token_payment_id=? WHERE id=?""",
                 (payment_id, reservation_id))
    pin = _issue_checkin_pin(conn, reservation_id)
    # Unified payment ledger: legacy token-only payment is a checkout too.
    try:
        if not conn.execute(
                "SELECT 1 FROM checkout_payments WHERE reservation_id=?",
                (reservation_id,)).fetchone():
            conn.execute(
            """INSERT OR IGNORE INTO checkout_payments(purpose,reservation_id,
               phone,token_amount_paise,food_amount_paise,amount_paise,status,
               provider,gateway_payment_id,idempotency_key,created_at,paid_at)
               VALUES('reservation_token',?,?,?,0,?,'captured',?,?,?,?,?)""",
            (reservation_id, row["phone"], row["token_amount_paise"],
             row["token_amount_paise"],
             "razorpay" if payment_id and not str(payment_id).startswith("mock")
             else "mock", payment_id, f"token-{reservation_id}",
             _now(), _now()))
    except Exception:
        pass
    conn.commit()
    row = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (reservation_id,)).fetchone()
    return {"id": reservation_id, "status": "confirmed",
            "confirmation_code": row["confirmation_code"],
            "date": row["date"], "time": row["time"],
            "party_size": row["party_size"], "table_code": row["table_code"],
            "token_status": "paid",
            "token_amount_paise": row["token_amount_paise"],
            **_checkin_payload(row, pin)}


def check_in_reservation(conn, reference=None, phone=None, pin=None,
                         staff_username="staff"):
    """Staff-verified arrival. Reference (BB-XXXXXX) or booking phone +
    one-time PIN. On success the token becomes bill credit locked to the
    reservation's table+phone (redeemed by orders.place_order); the PIN
    cannot be reused. Wrong PINs count toward a lockout."""
    expire_stale_holds(conn)
    pin = str(pin or "").strip()
    # Accept a scanned QR string CAFEFLOW:BB-XXXXXX:123456 as reference.
    ref = str(reference or "").strip().upper()
    if ref.startswith("CAFEFLOW:"):
        parts = ref.split(":")
        if len(parts) == 3:
            ref, pin = parts[1], pin or parts[2]
    if not pin:
        raise CheckinError("Enter the customer's check-in PIN.")
    row = None
    if ref and ref.replace("+", "").replace(" ", "").isdigit():
        phone = ref  # staff typed a phone in the reference box
        ref = ""
    if ref:
        row = conn.execute(
            "SELECT * FROM reservations WHERE confirmation_code=?",
            (ref,)).fetchone()
    elif phone:
        row = conn.execute(
            """SELECT * FROM reservations WHERE phone=?
               AND status='confirmed' AND token_status='paid'
               ORDER BY date, time LIMIT 1""",
            (str(phone).strip(),)).fetchone()
    else:
        raise CheckinError("Enter the booking reference or phone number.")
    if not row:
        raise CheckinError("Booking not found. Check the reference or phone.", 404)
    if row["status"] in ("expired", "cancelled", "no_show"):
        raise CheckinError(
            f"This booking is {row['status']} and cannot be checked in. "
            "No token credit applies.", 409)
    has_paid_preorder = bool(conn.execute(
        """SELECT 1 FROM orders WHERE reservation_id=? AND kind='preorder'
           AND status='scheduled' AND payment_status IN ('paid','captured')
           LIMIT 1""", (row["id"],)).fetchone()) \
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='orders'").fetchone() else False
    if row["status"] != "confirmed" or not (
            row["token_status"] == "paid" or has_paid_preorder):
        raise CheckinError(
            "This booking has no paid token or pre-order to check in "
            "against.", 409)
    if row["checkin_status"] in ("checked_in", "redeemed") or row["checked_in_at"]:
        raise CheckinError(
            "This PIN has already been used — the guest is checked in. "
            "A PIN works only once.", 409)
    now = cafe_now().replace(tzinfo=None)
    slot = datetime.fromisoformat(f"{row['date']}T{row['time']}:00")
    if now.date() < slot.date():
        raise CheckinError(
            f"This booking is for {row['date']} at {row['time']}. "
            "Check-in opens on the booking day.", 409)
    if now > slot + timedelta(minutes=CHECKIN_GRACE_MINUTES):
        raise CheckinError(
            "The check-in window has passed (30-minute grace after the "
            "slot). Treat as a no-show; no token credit applies.", 409)
    if row["checkin_locked_until"] and row["checkin_locked_until"] > _now():
        raise CheckinError(
            "Too many wrong PIN attempts. Check-in is locked for a few "
            "minutes — verify the guest's phone number meanwhile.", 429)
    if not row["checkin_pin_hash"] or not secrets.compare_digest(
            _hash_pin(row["checkin_pin_salt"] or "", pin),
            row["checkin_pin_hash"]):
        attempts = (row["checkin_attempts"] or 0) + 1
        locked_until = None
        if attempts >= CHECKIN_MAX_ATTEMPTS:
            locked_until = (now + timedelta(
                minutes=CHECKIN_LOCKOUT_MINUTES)).isoformat(timespec="seconds")
        conn.execute(
            """UPDATE reservations SET checkin_attempts=?,
               checkin_locked_until=? WHERE id=?""",
            (attempts, locked_until, row["id"]))
        conn.commit()
        if locked_until:
            raise CheckinError(
                "Wrong PIN. Check-in locked for 15 minutes after "
                f"{CHECKIN_MAX_ATTEMPTS} wrong attempts.", 429)
        raise CheckinError(
            f"Wrong PIN. {CHECKIN_MAX_ATTEMPTS - attempts} attempt(s) left "
            "before lockout.")
    conn.execute(
        """UPDATE reservations SET checkin_status='checked_in',
           checked_in_at=?, checked_in_by=?, checkin_attempts=0,
           checkin_locked_until=NULL WHERE id=?""",
        (_now(), staff_username, row["id"]))
    # Auto-fire paid pre-orders at check-in (customer copy promises this;
    # staff no longer need the manual Fire button for checked-in guests).
    fired = 0
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='orders'").fetchone():
        cur = conn.execute(
            """UPDATE orders SET status='accepted', accepted_at=?
               WHERE reservation_id=? AND kind='preorder'
                 AND status='scheduled'
                 AND payment_status IN ('paid','captured')""",
            (_now(), row["id"]))
        fired = cur.rowcount
    conn.commit()
    return {"id": row["id"], "status": "checked_in",
            "confirmation_code": row["confirmation_code"],
            "name": row["name"], "phone": row["phone"],
            "date": row["date"], "time": row["time"],
            "party_size": row["party_size"], "table_code": row["table_code"],
            "token_credit_paise": row["token_amount_paise"],
            "checked_in_by": staff_username,
            "preorders_fired": fired,
            "message": (f"Checked in. ₹{row['token_amount_paise'] // 100} token "
                        f"credit is locked to table {row['table_code']} and "
                        "will be deducted from the first bill.")}


def awaiting_checkins(conn):
    """Today's paid bookings staff may check in (no PIN material exposed)."""
    expire_stale_holds(conn)
    rows = conn.execute(
        """SELECT id, name, phone, date, time, party_size, confirmation_code,
                  table_code, token_amount_paise, checkin_status, checked_in_at
           FROM reservations
           WHERE date=? AND status='confirmed'
             AND (token_status='paid' OR EXISTS (
               SELECT 1 FROM orders o WHERE o.reservation_id=reservations.id
                 AND o.kind='preorder' AND o.status='scheduled'
                 AND o.payment_status IN ('paid','captured')))
           ORDER BY time, id""", (today().isoformat(),)).fetchall()
    return {"date": today().isoformat(),
            "bookings": [dict(r) for r in rows]}


# ------------------------------------------------- late-arrival reallocation
# Guest missed the slot (grace passed / marked no-show / hold expired) but
# shows up with the booking PIN/QR. Staff verify identity, see tables that
# are actually free now, and allot the same or another table. Paid token
# credit carries to the new table+phone and deducts once on the first
# bill; unpaid guests are seated with no credit. No table free -> waitlist
# with the credit explicitly preserved, never silently lost.
TABLE_SEATS = {"W1": 2, "W2": 2, "W3": 2, "C1": 4, "C2": 2,
               "S1": 1, "S2": 1, "S3": 1, "G1": 6,
               "B1": 2, "B2": 2, "B3": 2}
TABLE_ZONES = {"W1": "window", "W2": "window", "W3": "window",
               "C1": "plant corner", "C2": "lamp corner",
               "S1": "study counter", "S2": "study counter",
               "S3": "study counter", "G1": "group table",
               "B1": "bar", "B2": "bar", "B3": "bar"}


def _find_booking(conn, reference, phone):
    """Resolve ref / QR string / phone to (row, pin_from_qr). Phone lookup
    prefers today's latest booking so a late guest is found even when the
    booking was marked no-show or the hold expired."""
    ref = str(reference or "").strip().upper()
    pin = None
    if ref.startswith("CAFEFLOW:"):
        parts = ref.split(":")
        if len(parts) == 3:
            ref, pin = parts[1], parts[2]
    if ref and ref.replace("+", "").replace(" ", "").isdigit():
        phone, ref = ref, ""
    if ref:
        return conn.execute(
            "SELECT * FROM reservations WHERE confirmation_code=?",
            (ref,)).fetchone(), pin
    if phone:
        return conn.execute(
            """SELECT * FROM reservations WHERE phone=?
               AND date<=? AND status!='cancelled'
               ORDER BY date DESC, time DESC, id DESC LIMIT 1""",
            (str(phone).strip(), today().isoformat())).fetchone(), pin
    return None, pin


def _verify_guest_identity(conn, row, pin, phone):
    """Paid booking: PIN required, wrong PINs count toward the same
    lockout as check-in. Unpaid booking (no PIN was ever issued): staff
    must enter the booking phone as well as the reference. Verification
    alone does not consume the PIN; allotment does."""
    if row["checkin_pin_hash"]:
        pin = str(pin or "").strip()
        if not pin:
            raise CheckinError("Enter the customer's check-in PIN.")
        if row["checkin_locked_until"] and row["checkin_locked_until"] > _now():
            raise CheckinError(
                "Too many wrong PIN attempts. Locked for a few minutes — "
                "verify the guest's phone number meanwhile.", 429)
        if not secrets.compare_digest(
                _hash_pin(row["checkin_pin_salt"] or "", pin),
                row["checkin_pin_hash"]):
            attempts = (row["checkin_attempts"] or 0) + 1
            locked_until = None
            if attempts >= CHECKIN_MAX_ATTEMPTS:
                locked_until = (cafe_now().replace(tzinfo=None) + timedelta(
                    minutes=CHECKIN_LOCKOUT_MINUTES)).isoformat(
                        timespec="seconds")
            conn.execute(
                """UPDATE reservations SET checkin_attempts=?,
                   checkin_locked_until=? WHERE id=?""",
                (attempts, locked_until, row["id"]))
            conn.commit()
            if locked_until:
                raise CheckinError(
                    "Wrong PIN. Locked for 15 minutes after "
                    f"{CHECKIN_MAX_ATTEMPTS} wrong attempts.", 429)
            raise CheckinError(
                f"Wrong PIN. {CHECKIN_MAX_ATTEMPTS - attempts} attempt(s) "
                "left before lockout.")
    else:
        entered = str(phone or "").strip()
        if not entered or entered != row["phone"]:
            raise CheckinError(
                "This booking has no PIN (no token paid). Enter the "
                "booking reference and the guest's phone number to verify.")


def _token_credit_paise(row):
    """Credit that can still be honoured: paid, or kept/credit under the
    late policy. Refunded / pending / none: no credit."""
    if row["token_amount_paise"] and row["token_status"] in (
            "paid", "kept", "credit"):
        return int(row["token_amount_paise"])
    return 0


def _occupied_tables_now(conn, exclude_reservation_id=None):
    """Tables genuinely unavailable right now: active kitchen orders,
    checked-in guests, and reservations covering now or starting within
    45 minutes. The late guest's own booking never blocks itself."""
    now = cafe_now().replace(tzinfo=None)
    occupied = {}
    has_tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name='cafe_tables'").fetchone()
    if has_tables:
        for r in conn.execute(
                """SELECT DISTINCT t.label FROM orders o
                   JOIN cafe_tables t ON t.id=o.table_id
                   WHERE o.status IN ('placed','accepted','preparing','ready')
                     AND date(o.placed_at)=?""",
                (today().isoformat(),)).fetchall():
            occupied[r["label"]] = "order in progress"
    for r in conn.execute(
            """SELECT id, table_code, date, time, status, checkin_status
               FROM reservations
               WHERE date=? AND table_code IS NOT NULL
                 AND (status IN ('confirmed','hold')
                      OR checkin_status='checked_in')""",
            (today().isoformat(),)).fetchall():
        if exclude_reservation_id and r["id"] == exclude_reservation_id:
            continue
        if r["checkin_status"] == "checked_in":
            occupied[r["table_code"]] = "guest checked in"
            continue
        slot = datetime.fromisoformat(f"{r['date']}T{r['time']}:00")
        if slot - timedelta(minutes=45) <= now < slot + timedelta(minutes=60):
            occupied[r["table_code"]] = f"reserved {r['time']}"
    return occupied


def available_tables_now(conn, party_size, exclude_reservation_id=None,
                         original_table=None):
    """Free tables that fit the party, original table first, then the
    smallest fitting table (keeps big tables for big parties)."""
    occupied = _occupied_tables_now(conn, exclude_reservation_id)
    seats, zones = dict(TABLE_SEATS), dict(TABLE_ZONES)
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name='cafe_tables'").fetchone():
        for r in conn.execute(
                "SELECT label, zone, seats FROM cafe_tables "
                "WHERE status='active'").fetchall():
            seats[r["label"]], zones[r["label"]] = r["seats"], r["zone"]
    free = [{"table_code": code, "zone": zones.get(code, ""),
             "seats": seats[code],
             "is_original": code == original_table}
            for code in TABLE_CODES
            if code not in occupied and seats.get(code, 0) >= int(party_size)]
    free.sort(key=lambda t: (not t["is_original"], t["seats"], t["table_code"]))
    return free, occupied


def _late_booking_payload(conn, row):
    slot = datetime.fromisoformat(f"{row['date']}T{row['time']}:00")
    now = cafe_now().replace(tzinfo=None)
    late_minutes = max(0, int((now - slot).total_seconds() // 60))
    credit = _token_credit_paise(row)
    tables, occupied = available_tables_now(
        conn, row["party_size"], exclude_reservation_id=row["id"],
        original_table=row["table_code"])
    return {
        "id": row["id"], "confirmation_code": row["confirmation_code"],
        "name": row["name"], "phone": row["phone"],
        "date": row["date"], "time": row["time"],
        "party_size": row["party_size"], "status": row["status"],
        "original_table_code": row["original_table_code"] or row["table_code"],
        "table_code": row["table_code"],
        "checkin_status": row["checkin_status"],
        "token_status": row["token_status"],
        "token_credit_paise": credit,
        "late_minutes": late_minutes,
        "is_late": now > slot + timedelta(minutes=CHECKIN_GRACE_MINUTES),
        "available_tables": tables,
        "occupied_tables": occupied,
        "waitlisted": row["checkin_status"] == "waitlisted",
    }


def lookup_late_guest(conn, reference=None, phone=None, pin=None):
    """Staff lookup for a late guest. Verifies PIN (paid) or ref+phone
    (unpaid) without consuming anything; returns booking + free tables."""
    expire_stale_holds(conn)
    row, qr_pin = _find_booking(conn, reference, phone)
    if not row:
        raise CheckinError("Booking not found. Check the reference or phone.", 404)
    _verify_guest_identity(conn, row, pin or qr_pin, phone)
    if row["status"] == "cancelled":
        raise CheckinError("This booking was cancelled and cannot be "
                           "seated against it.", 409)
    if row["checkin_status"] == "redeemed" or row["token_credit_order_id"]:
        raise CheckinError("This booking's token was already deducted "
                           "from a bill. It cannot be used again.", 409)
    slot = datetime.fromisoformat(f"{row['date']}T{row['time']}:00")
    if cafe_now().replace(tzinfo=None).date() < slot.date():
        raise CheckinError(
            f"This booking is for {row['date']} at {row['time']} — not "
            "today, so there is nothing to reallocate yet.", 409)
    payload = _late_booking_payload(conn, row)
    if row["checkin_status"] == "checked_in":
        payload["already_checked_in"] = True
        payload["message"] = (
            f"Already checked in at table {row['table_code']}. "
            "No reallocation needed.")
    elif payload["available_tables"]:
        payload["message"] = (
            f"Verified. {len(payload['available_tables'])} table(s) free "
            "now — pick one to allot.")
    else:
        payload["message"] = (
            "Verified, but no table that fits is free right now. "
            "Add the guest to the waitlist — "
            + (f"their ₹{payload['token_credit_paise'] // 100} token "
               "credit stays preserved for today's bill."
               if payload["token_credit_paise"] else
               "seat them when a table frees up."))
    return payload


def reallocate_late_guest(conn, reference=None, phone=None, pin=None,
                          table_code=None, waitlist=False,
                          staff_username="staff"):
    """Allot a late guest a table (same or another) or waitlist them.
    Runs under BEGIN IMMEDIATE with availability re-checked inside the
    transaction, so two staff cannot allot the same table or spend the
    token twice. Repeating the same allotment is an idempotent replay;
    allotting a different table after success is a conflict."""
    expire_stale_holds(conn)
    row, qr_pin = _find_booking(conn, reference, phone)
    if not row:
        raise CheckinError("Booking not found. Check the reference or phone.", 404)
    _verify_guest_identity(conn, row, pin or qr_pin, phone)
    table_code = (table_code or "").strip().upper() or None
    if table_code and table_code not in TABLE_CODES:
        raise CheckinError("Unknown table. Pick a table from the list.")
    if not table_code and not waitlist:
        raise CheckinError("Pick a table to allot, or add the guest to "
                           "the waitlist.")
    conn.commit()  # flush lazy-expiry writes before the write transaction
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM reservations WHERE id=?",
                           (row["id"],)).fetchone()
        if row["status"] == "cancelled":
            raise CheckinError("This booking was cancelled.", 409)
        if row["checkin_status"] == "redeemed" or row["token_credit_order_id"]:
            raise CheckinError("This booking's token was already deducted "
                               "from a bill. It cannot be used again.", 409)
        slot = datetime.fromisoformat(f"{row['date']}T{row['time']}:00")
        now = cafe_now().replace(tzinfo=None)
        if now.date() < slot.date():
            raise CheckinError("This booking is not for today yet.", 409)
        late_minutes = max(0, int((now - slot).total_seconds() // 60))
        credit = _token_credit_paise(row)
        original = row["original_table_code"] or row["table_code"]
        if row["checkin_status"] == "checked_in":
            if table_code and table_code == row["table_code"]:
                conn.commit()
                return {**_late_booking_payload(conn, row),
                        "status": "allotted", "idempotent_replay": True,
                        "message": f"Already allotted table {table_code}."}
            raise CheckinError(
                f"Guest already checked in at table {row['table_code']}. "
                "The PIN cannot allot a second table.", 409)
        if waitlist and not table_code:
            if row["checkin_status"] != "waitlisted":
                conn.execute(
                    """UPDATE reservations SET checkin_status='waitlisted',
                       waitlisted_at=?, original_table_code=?,
                       late_minutes=? WHERE id=?""",
                    (_now(), original, late_minutes, row["id"]))
                conn.execute(
                    """INSERT INTO reservation_reallocations
                       (reservation_id, action, original_table_code,
                        new_table_code, staff_username, late_minutes,
                        token_credit_paise, created_at)
                       VALUES (?, 'waitlisted', ?, NULL, ?, ?, ?, ?)""",
                    (row["id"], original, staff_username, late_minutes,
                     credit, _now()))
            conn.commit()
            row = conn.execute("SELECT * FROM reservations WHERE id=?",
                               (row["id"],)).fetchone()
            return {**_late_booking_payload(conn, row),
                    "status": "waitlisted", "token_preserved": bool(credit),
                    "message": (
                        "On the waitlist. "
                        + (f"₹{credit // 100} token credit is preserved "
                           "and will deduct from today's first bill once "
                           "seated; if no table frees up, refund it at "
                           "the counter." if credit else
                           "Seat the guest when a table frees up — "
                           "normal billing, no token to adjust."))}
        tables, _ = available_tables_now(
            conn, row["party_size"], exclude_reservation_id=row["id"],
            original_table=original)
        if table_code not in [t["table_code"] for t in tables]:
            raise CheckinError(
                f"Table {table_code} is not free (or does not fit "
                f"{row['party_size']} guests) right now. Pick another "
                "from the available list.", 409)
        conn.execute(
            """UPDATE reservations SET status='confirmed', date=?,
               table_code=?, original_table_code=?, checkin_status='checked_in',
               checked_in_at=?, checked_in_by=?, checkin_attempts=0,
               checkin_locked_until=NULL, reallocated_at=?,
               reallocated_by=?, late_minutes=?, waitlisted_at=NULL,
               token_status=CASE WHEN ? > 0 THEN 'paid' ELSE token_status END
               WHERE id=?""",
            (today().isoformat(), table_code, original, _now(),
             staff_username, _now(), staff_username, late_minutes,
             credit, row["id"]))
        conn.execute(
            """INSERT INTO reservation_reallocations
               (reservation_id, action, original_table_code, new_table_code,
                staff_username, late_minutes, token_credit_paise, created_at)
               VALUES (?, 'allotted', ?, ?, ?, ?, ?, ?)""",
            (row["id"], original, table_code, staff_username, late_minutes,
             credit, _now()))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    row = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (row["id"],)).fetchone()
    return {**_late_booking_payload(conn, row), "status": "allotted",
            "table_code": table_code, "token_credit_paise": credit,
            "message": (
                f"Table {table_code} allotted"
                + (f" (originally {original})" if original != table_code
                   else "")
                + (f". ₹{credit // 100} token credit is locked to this "
                   "table and will be deducted from the first bill."
                   if credit else
                   ". No token was paid, so normal billing applies."))}


def cancel_reservation_policy(conn, row):
    """Returns (token_status_after, refund_due). Free cancel >=2h before
    slot refunds token; late/no-show keeps it or cafe credit per setting."""
    if not row["token_amount_paise"] or row["token_status"] != "paid":
        return row["token_status"], False
    slot = datetime.fromisoformat(f"{row['date']}T{row['time']}:00")
    if cafe_now().replace(tzinfo=None) <= slot - timedelta(hours=2):
        return "refunded", True
    return ("credit" if get_setting(conn, "token_late_policy") == "credit"
            else "kept"), False


def confirm_reservation(conn, reservation_id, confirm_code,
                        allow_unpaid_token=False):
    """Hold -> confirmed with the code sent to the customer's phone."""
    expire_stale_holds(conn)
    row = conn.execute("SELECT * FROM reservations WHERE id = ?",
                       (reservation_id,)).fetchone()
    if not row:
        raise ValueError("Reservation not found.")
    if row["status"] == "confirmed":
        return {"id": row["id"], "confirmation_code": row["confirmation_code"],
                "status": "confirmed", "date": row["date"], "time": row["time"],
                "party_size": row["party_size"]}
    if row["status"] != "hold":
        raise ValueError(
            f"This hold has {row['status']}. Please book again.")
    if row["token_status"] == "pending" and not allow_unpaid_token:
        # A token booking confirms only when the token is PAID (or staff /
        # explicit demo override upstream). The hold code alone is not payment.
        raise ValueError(
            "Token payment is still pending. Pay the token to confirm "
            "this booking.")
    if not confirm_code or str(confirm_code).strip() != (row["confirm_code"] or ""):
        raise ValueError("Wrong confirmation code. Check the code sent to your phone.")
    conn.execute("UPDATE reservations SET status = 'confirmed' WHERE id = ?",
                 (reservation_id,))
    conn.commit()
    return {"id": row["id"], "confirmation_code": row["confirmation_code"],
            "status": "confirmed", "date": row["date"], "time": row["time"],
            "party_size": row["party_size"]}


def slot_availability(conn, res_date, table_code=None):
    """Slot capacity + honest per-table state. A table is Taken at a slot
    only when an active reservation actually holds that table_code (or the
    whole slot is at capacity); seeded legacy rows without a table_code
    count toward capacity but never fake a specific table as taken."""
    expire_stale_holds(conn)
    rows = conn.execute(
        """SELECT time, COUNT(*) AS tables, COALESCE(SUM(party_size),0) AS covers
           FROM reservations WHERE date = ? AND status IN ('confirmed','hold')
           GROUP BY time""",
        (res_date,),
    ).fetchall()
    used = {r["time"]: r for r in rows}
    taken_rows = conn.execute(
        """SELECT time, table_code FROM reservations
           WHERE date = ? AND status IN ('confirmed','hold')
             AND table_code IS NOT NULL""",
        (res_date,)).fetchall()
    taken = {}
    for r in taken_rows:
        taken.setdefault(r["time"], set()).add(r["table_code"])
    table_code = (table_code or "").strip().upper() or None
    slots = []
    for t in TIME_SLOTS:
        covers_left = SLOT_CAPACITY_COVERS - (used[t]["covers"] if t in used else 0)
        tables_left = SLOT_CAPACITY_TABLES - (used[t]["tables"] if t in used else 0)
        slot = {"time": t, "covers_left": covers_left, "tables_left": tables_left,
                "taken_tables": sorted(taken.get(t, ()))}
        if table_code:
            slot["table_code"] = table_code
            slot["table_free"] = bool(
                table_code not in taken.get(t, set())
                and covers_left > 0 and tables_left > 0)
        slots.append(slot)
    return slots


def tables_available_on(conn, res_date):
    """Count of floor-plan tables with at least one free slot that day."""
    slots = slot_availability(conn, res_date)
    free = 0
    for code in TABLE_CODES:
        if any(code not in s["taken_tables"] and s["covers_left"] > 0
               and s["tables_left"] > 0 for s in slots):
            free += 1
    return free


def mark_no_show(conn, reservation_id):
    """Owner marks a no-show: reputation counter up, flag at 2+."""
    row = conn.execute("SELECT * FROM reservations WHERE id = ?",
                       (reservation_id,)).fetchone()
    if not row:
        raise ValueError("Reservation not found.")
    conn.execute("UPDATE reservations SET status = 'no_show' WHERE id = ?",
                 (reservation_id,))
    if row["customer_id"]:
        conn.execute(
            """UPDATE customers SET no_show_count = no_show_count + 1,
               prank_flag = CASE WHEN no_show_count + 1 >= 2 THEN 1
                                 ELSE prank_flag END
               WHERE id = ?""", (row["customer_id"],))
    conn.commit()
    cust = conn.execute("SELECT no_show_count, prank_flag FROM customers WHERE id = ?",
                        (row["customer_id"],)).fetchone()
    return {"id": reservation_id, "status": "no_show",
            "customer_no_shows": cust["no_show_count"] if cust else None,
            "deposit_required_next_time": bool(cust and cust["prank_flag"])}


def suspicious_reservation_sources(conn, min_events=3):
    """Owner alert feed: phones/IPs with many expired holds, no-shows or
    cancellations — the prank pattern."""
    expire_stale_holds(conn)
    by_phone = conn.execute(
        """SELECT phone, COUNT(*) AS events,
                  SUM(status='expired') AS expired_holds,
                  SUM(status='no_show') AS no_shows,
                  SUM(status='cancelled') AS cancelled
           FROM reservations
           WHERE status IN ('expired','no_show','cancelled')
           GROUP BY phone HAVING events >= ? ORDER BY events DESC LIMIT 20""",
        (min_events,),
    ).fetchall()
    by_ip = conn.execute(
        """SELECT source_ip, COUNT(*) AS bookings, COUNT(DISTINCT phone) AS phones
           FROM reservations
           WHERE source_ip IS NOT NULL AND date >= ?
           GROUP BY source_ip HAVING bookings >= ? ORDER BY bookings DESC LIMIT 20""",
        (today().isoformat(), min_events),
    ).fetchall()
    return {"phones": [dict(r) for r in by_phone],
            "ips": [dict(r) for r in by_ip]}


def cancel_reservations_from_source(conn, phone=None, source_ip=None):
    """One-tap owner cleanup: cancel all active holds/bookings from a
    phone or IP, and flag the phone(s) involved."""
    if not phone and not source_ip:
        raise ValueError("Provide phone or source_ip.")
    expire_stale_holds(conn)
    if phone:
        rows = conn.execute(
            """SELECT id, customer_id FROM reservations
               WHERE phone = ? AND status IN ('hold','confirmed') AND date >= ?""",
            (phone, today().isoformat())).fetchall()
    else:
        rows = conn.execute(
            """SELECT id, customer_id FROM reservations
               WHERE source_ip = ? AND status IN ('hold','confirmed') AND date >= ?""",
            (source_ip, today().isoformat())).fetchall()
    for r in rows:
        conn.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?",
                     (r["id"],))
        if r["customer_id"]:
            conn.execute("UPDATE customers SET prank_flag = 1 WHERE id = ?",
                         (r["customer_id"],))
    conn.commit()
    return {"cancelled": len(rows), "phone": phone, "source_ip": source_ip}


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
            try:
                import coupons as _coupons
                d.update(_coupons.rules_from_offer(r))
            except Exception:
                pass
            out.append(d)
    return out


def parse_offer_prompt(prompt, conn=None, settings=None):
    """Coupon Builder v2 prompt parse: discount type (percent/flat/full),
    eligible dishes/categories, min order, max cap, dates, vibe.
    Groq when configured + deterministic fallback (coupons.py).
    Never extracts/invents a coupon code."""
    text = (prompt or "").strip()
    if not text:
        raise ValueError("Prompt is required.")
    import coupons
    items = coupons.menu_items(conn) if conn is not None else [
        {"id": i + 1, "name": m["item"], "category": m["category"]}
        for i, m in enumerate(MENU)]
    rules, parser = coupons.parse_prompt_rules(
        text, conn=conn, items=items, settings=settings)
    if not rules:
        raise ValueError(
            "Could not find a discount like '20% off', '₹100 off' or "
            "'full discount' in the prompt.")
    low = text.lower()
    starts = today()
    if "weekend" in low:
        offset = (5 - starts.weekday()) % 7
        starts = starts + timedelta(days=offset)
        ends = starts + timedelta(days=1)
        duration = "This Weekend Only"
    elif "tomorrow" in low:
        starts = starts + timedelta(days=1)
        ends = starts
        duration = "Tomorrow Only"
    elif "today" in low:
        ends = starts
        duration = "Today Only"
    else:
        # Explicit date range wins over "N days".
        try:
            import themes as _themes
            ds, de = _themes._parse_dates(text, None)
            if ds != today() or de != today() + timedelta(days=2):
                starts, ends = ds, de
                duration = f"{starts.isoformat()} to {ends.isoformat()}"
            else:
                raise ValueError
        except Exception:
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
    if rules["discount_type"] == "full":
        title = "FULL DISCOUNT"
    elif rules["discount_type"] == "flat":
        title = f"{coupons.rupees(rules['discount_value_paise'])} OFF"
    else:
        title = f"{rules['discount_percent']}% OFF"
    scope = (", ".join(rules.get("eligible_item_names") or [])
             or ", ".join(rules["eligible_categories"])
             or "Entire Menu")
    category = ("all coffees"
                if set(rules["eligible_categories"]) ==
                {"Coffee", "Cold & Matcha", "Signature"}
                else ", ".join(rules["eligible_categories"])
                if rules["eligible_type"] == "categories"
                else "selected dishes" if rules["eligible_type"] == "items"
                else "everything")
    return {
        **rules,
        "category": category,
        "starts_on": starts.isoformat(),
        "ends_on": ends.isoformat(),
        "duration_label": duration,
        "vibe": vibe,
        "title": title,
        "subtitle": scope.title() if scope != "Entire Menu" else scope,
        "parser": parser,
    }


def publish_banner_offer(conn, prompt, coupon_code, per_customer_limit=1,
                         rules_override=None, settings=None,
                         total_redemption_limit=None):
    """Publish an AI-banner offer. Owner-entered coupon code is mandatory.
    rules_override = owner-edited Coupon Builder rules from preview."""
    import coupons
    coupons.ensure_coupon_schema(conn)
    code = _require_owner_coupon(coupon_code)
    parsed = parse_offer_prompt(prompt, conn=conn, settings=settings)
    if rules_override:
        rules = coupons.normalize_rules(
            {**parsed, **rules_override}, conn=conn)
    else:
        if parsed.get("needs_full_discount_confirm"):
            raise ValueError(
                "Full discount makes eligible items free. Confirm it in "
                "the coupon builder before publishing.")
        rules = coupons.normalize_rules(parsed, conn=conn)
    existing = conn.execute(
        "SELECT id FROM offers WHERE coupon_code = ?", (code,)).fetchone()
    if existing:
        raise CouponRequiredError(f"Coupon code {code} already exists. Choose another.")
    offer_id = coupons.insert_offer(
        conn, f"{parsed['title']} — {parsed['subtitle']}", code, rules,
        "public", parsed["starts_on"], parsed["ends_on"],
        per_customer_limit, total_redemption_limit, banner_prompt=prompt)
    conn.commit()
    return {"id": offer_id, "coupon_code": code, **parsed, **rules}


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
                             discount_percent, valid_days=14, max_recipients=500,
                             messaging_settings=None, rules_override=None):
    """Segment inactive customers and 'send' a mock WhatsApp campaign.
    The coupon code must be created by the owner."""
    import coupons
    coupons.ensure_coupon_schema(conn)
    code = _require_owner_coupon(coupon_code)
    if conn.execute("SELECT id FROM offers WHERE coupon_code = ?", (code,)).fetchone():
        raise CouponRequiredError(f"Coupon code {code} already exists. Choose another.")
    if rules_override:
        rules = coupons.normalize_rules(
            {"discount_percent": int(discount_percent), **rules_override},
            conn=conn)
    else:
        rules = coupons.normalize_rules(
            {"discount_type": "percent",
             "discount_percent": int(discount_percent)}, conn=conn)
    segment = inactive_customers(conn, inactive_days, limit=max_recipients)
    starts = today()
    ends = starts + timedelta(days=int(valid_days) - 1)
    offer_id = coupons.insert_offer(
        conn, name, code, rules, "inactive", starts.isoformat(),
        ends.isoformat(), 1)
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
        messaging.send_message(
            conn, c["phone"],
            f"Hi {c['name'].split()[0]}, we miss you at Brew & Bean! "
            f"Use code {code}: {rules['terms']}, valid till {ends.isoformat()}. "
            f"Reply STOP to opt out.",
            customer_id=c["id"], campaign_id=campaign_id,
            settings=messaging_settings, kind="offer",
            offer_params=[c['name'].split()[0], str(discount_percent), code,
                          ends.isoformat()])
    conn.commit()
    return {"campaign_id": campaign_id, "offer_id": offer_id, "coupon_code": code,
            "terms": rules["terms"],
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
    total_limit = offer["total_redemption_limit"] \
        if "total_redemption_limit" in offer.keys() else None
    if total_limit:
        total_used = conn.execute(
            "SELECT COUNT(*) AS n FROM redemptions WHERE offer_id = ?",
            (offer["id"],)).fetchone()["n"]
        if total_used >= total_limit:
            raise RedemptionError(
                "This coupon has reached its total redemption limit.")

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
        """SELECT id, name, phone, date, time, party_size, status, confirmation_code, table_code, token_amount_paise, token_status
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
def answer_owner_query(conn, query, role="owner", staff_username=None,
                       settings=None):
    """Owner AI Data Assistant (data_assistant.py): plain English/Hinglish
    -> allowlisted intent -> fixed read-only query. Groq may classify when
    configured; it can never supply SQL. See data_assistant for the full
    intent list and safety contract."""
    import data_assistant
    return data_assistant.answer(conn, query, role=role,
                                 staff_username=staff_username,
                                 settings=settings)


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
