"""Customer phone auth (Phase B3+): one-time code sign-in.

Design: phone is the identity (same key as Mehmaan Memory / reservations /
orders). Request a 6-digit code -> mock WhatsApp/SMS log in demo (real
WhatsApp/SMS in production, code NEVER returned by the API there) -> verify
-> signed Flask session with customer keys, separate from the owner flag.

Codes are hashed at rest (salted SHA-256), expire in 5 minutes, max 5
verify attempts, single use. Service layer style: no Flask imports.
"""
import hashlib
import secrets
from datetime import timedelta

import core
import messaging

CODE_TTL_MINUTES = 5
MAX_ATTEMPTS = 5

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_codes (
    id INTEGER PRIMARY KEY,
    phone TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_codes_phone ON auth_codes(phone, id);
"""


class AuthError(ValueError):
    """Validation/auth failure -> HTTP 400 (401 where noted by blueprint)."""


def ensure_auth_schema(conn):
    conn.executescript(AUTH_SCHEMA)
    conn.commit()


def normalize_phone(phone):
    p = "".join(ch for ch in str(phone or "") if ch.isdigit() or ch == "+")
    if p.startswith("+91") and len(p) == 13:
        p = p[3:]
    elif p.startswith("91") and len(p) == 12:
        p = p[2:]
    if len(p) != 10 or not p.isdigit():
        raise AuthError("Enter a valid 10-digit phone number.")
    return p


def _hash(salt, phone, code):
    return hashlib.sha256(f"{salt}|{phone}|{code}".encode()).hexdigest()


def request_code(conn, phone, messaging_settings=None):
    """Create + 'send' a code. Returns the plaintext code ONLY so the
    blueprint can include it as labelled demo_code when DEMO_MODE is on;
    production must never return it."""
    phone = normalize_phone(phone)
    code = f"{secrets.randbelow(900000) + 100000:06d}"
    salt = secrets.token_hex(8)
    now = core.cafe_now().replace(tzinfo=None)
    # Invalidate older unconsumed codes for this phone.
    conn.execute(
        "UPDATE auth_codes SET consumed_at = ? WHERE phone = ? AND consumed_at IS NULL",
        (now.isoformat(timespec="seconds"), phone))
    conn.execute(
        """INSERT INTO auth_codes (phone, code_hash, salt, expires_at, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (phone, _hash(salt, phone, code), salt,
         (now + timedelta(minutes=CODE_TTL_MINUTES)).isoformat(timespec="seconds"),
         now.isoformat(timespec="seconds")))
    customer = conn.execute(
        "SELECT id FROM customers WHERE phone = ?", (phone,)).fetchone()
    messaging.send_message(
        conn, phone,
        f"Brew & Bean sign-in code: {code}. "
        f"Valid {CODE_TTL_MINUTES} minutes. Never share it.",
        customer_id=customer["id"] if customer else None,
        settings=messaging_settings,
        template="cafeflow_otp", template_params=[code])
    conn.commit()
    return {"phone": phone, "code": code, "expires_in_minutes": CODE_TTL_MINUTES}


def verify_code(conn, phone, code, name=None):
    phone = normalize_phone(phone)
    code = str(code or "").strip()
    row = conn.execute(
        """SELECT * FROM auth_codes WHERE phone = ? AND consumed_at IS NULL
           ORDER BY id DESC LIMIT 1""", (phone,)).fetchone()
    if not row:
        raise AuthError("No code requested for this phone. Request a new code.")
    now = core.cafe_now().replace(tzinfo=None)
    if row["expires_at"] < now.isoformat(timespec="seconds"):
        raise AuthError("This code has expired. Request a new code.")
    if row["attempts"] >= MAX_ATTEMPTS:
        raise AuthError("Too many wrong attempts. Request a new code.")
    if not secrets.compare_digest(_hash(row["salt"], phone, code), row["code_hash"]):
        conn.execute("UPDATE auth_codes SET attempts = attempts + 1 WHERE id = ?",
                     (row["id"],))
        conn.commit()
        left = MAX_ATTEMPTS - row["attempts"] - 1
        raise AuthError(f"Wrong code. {left} attempt{'s' if left != 1 else ''} left.")
    conn.execute("UPDATE auth_codes SET consumed_at = ? WHERE id = ?",
                 (now.isoformat(timespec="seconds"), row["id"]))
    conn.commit()
    existing = conn.execute(
        "SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    display_name = (name or "").strip() or (existing["name"] if existing else "Guest")
    customer_id = core.upsert_customer(conn, display_name, phone)
    if name and existing and existing["name"] != display_name:
        conn.execute("UPDATE customers SET name = ? WHERE id = ?",
                     (display_name, customer_id))
        conn.commit()
    return customer_profile(conn, customer_id)


def customer_profile(conn, customer_id):
    c = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if not c:
        raise AuthError("Customer not found.")
    usual = None
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name='order_items'").fetchone():
        row = conn.execute(
            """SELECT oi.name_snapshot AS item, COUNT(*) AS n
               FROM order_items oi JOIN orders o ON o.id = oi.order_id
               WHERE o.customer_id = ? AND o.status IN ('served','closed')
               GROUP BY oi.name_snapshot ORDER BY n DESC LIMIT 1""",
            (customer_id,)).fetchone()
        usual = row["item"] if row else None
    return {
        "id": c["id"], "name": c["name"], "phone": c["phone"],
        "visit_count": c["visit_count"], "last_visit": c["last_visit"],
        "total_spend": c["total_spend"],
        "consent_marketing": bool(c["consent_marketing"]),
        "usual_item": usual,
        "returning": (c["visit_count"] or 0) > 0,
    }


def my_reservations(conn, customer_id, phone):
    core.expire_stale_holds(conn)
    rows = conn.execute(
        """SELECT id, date, time, party_size, status, confirmation_code, created_at, table_code, token_amount_paise, token_status
           FROM reservations WHERE customer_id = ? OR phone = ?
           ORDER BY date DESC, time DESC LIMIT 30""",
        (customer_id, phone)).fetchall()
    return {"reservations": [dict(r) for r in rows]}


def cancel_my_reservation(conn, customer_id, phone, reservation_id):
    row = conn.execute("SELECT * FROM reservations WHERE id = ?",
                       (reservation_id,)).fetchone()
    # Isolation: another customer's reservation looks exactly like not-found.
    if not row or not (row["customer_id"] == customer_id or row["phone"] == phone):
        raise AuthError("Reservation not found.")
    if row["status"] not in ("confirmed", "hold"):
        raise AuthError(f"This reservation is already {row['status']}.")
    token_status, refund_due = core.cancel_reservation_policy(conn, row)
    conn.execute("""UPDATE reservations SET status='cancelled',
                    token_status=? WHERE id=?""", (token_status, reservation_id))
    conn.commit()
    return {"id": reservation_id, "status": "cancelled",
            "token_status": token_status,
            "token_amount_paise": row["token_amount_paise"],
            "refund_due": refund_due}


def my_orders(conn, customer_id, phone):
    if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                        "AND name='orders'").fetchone():
        return {"orders": []}
    import orders as order_svc
    rows = conn.execute(
        """SELECT o.* FROM orders o
           JOIN table_sessions ts ON ts.id = o.session_id
           WHERE o.customer_id = ? OR ts.phone = ?
           ORDER BY o.id DESC LIMIT 20""",
        (customer_id, phone)).fetchall()
    return {"orders": [order_svc._order_dict(conn, r) for r in rows]}


def set_consent(conn, customer_id, consent):
    conn.execute("UPDATE customers SET consent_marketing = ? WHERE id = ?",
                 (1 if consent else 0, customer_id))
    conn.commit()
    return customer_profile(conn, customer_id)
