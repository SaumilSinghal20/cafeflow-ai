"""Staff accounts + roles (Phase B4).

Replaces the single demo owner login with staff_users:
  owner   - everything (campaigns, settings, staff management, refunds)
  manager - operations: kitchen, counter, orders, reservations, feedback
  kitchen - kitchen display only
  cashier - counter only

Passwords are werkzeug hashes. Demo users are seeded on startup with
documented demo passwords (README), each env-overridable; a real cafe
changes them in /admin (owner resets) and sets CAFEFLOW_DEMO_MODE=0.
Service-layer style: no Flask imports.
"""
import re

from werkzeug.security import check_password_hash, generate_password_hash

import core

ROLES = ("owner", "manager", "kitchen", "cashier")

STAFF_SCHEMA = """
CREATE TABLE IF NOT EXISTS staff_users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner','manager','kitchen','cashier')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_staff_username ON staff_users(username);
"""


class StaffError(ValueError):
    pass


def ensure_staff_schema(conn, demo_users=None):
    """Create table + seed demo staff if missing. demo_users is a list of
    (username, password, role). Existing users are never overwritten, so
    owner-changed passwords survive restarts/reseeds of other tables."""
    conn.executescript(STAFF_SCHEMA)
    for username, password, role in (demo_users or []):
        conn.execute(
            """INSERT OR IGNORE INTO staff_users
               (username, password_hash, role, active, created_at)
               VALUES (?, ?, ?, 1, ?)""",
            (username, generate_password_hash(password), role, core._now()))
    conn.commit()


def _public(row):
    return {"id": row["id"], "username": row["username"], "role": row["role"],
            "active": bool(row["active"]), "created_at": row["created_at"],
            "last_login_at": row["last_login_at"]}


def authenticate(conn, username, password):
    """Return public staff dict or None. Inactive users cannot log in."""
    row = conn.execute(
        "SELECT * FROM staff_users WHERE username = ?",
        (str(username or "").strip().lower(),)).fetchone()
    if not row or not row["active"]:
        return None
    if not check_password_hash(row["password_hash"], str(password or "")):
        return None
    conn.execute("UPDATE staff_users SET last_login_at = ? WHERE id = ?",
                 (core._now(), row["id"]))
    conn.commit()
    return _public(row)


def list_staff(conn):
    rows = conn.execute(
        "SELECT * FROM staff_users ORDER BY role, username").fetchall()
    return {"staff": [_public(r) for r in rows]}


def create_staff(conn, username, password, role):
    username = str(username or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", username):
        raise StaffError("Username must be 3-32 chars: letters, numbers, _ . -")
    if role not in ROLES:
        raise StaffError(f"Role must be one of: {', '.join(ROLES)}.")
    if len(str(password or "")) < 8:
        raise StaffError("Password must be at least 8 characters.")
    if conn.execute("SELECT 1 FROM staff_users WHERE username = ?",
                    (username,)).fetchone():
        raise StaffError(f"Username '{username}' already exists.")
    cur = conn.execute(
        """INSERT INTO staff_users (username, password_hash, role, active, created_at)
           VALUES (?, ?, ?, 1, ?)""",
        (username, generate_password_hash(str(password)), role, core._now()))
    conn.commit()
    return _public(conn.execute(
        "SELECT * FROM staff_users WHERE id = ?", (cur.lastrowid,)).fetchone())


def set_active(conn, staff_id, active, acting_staff_id=None):
    row = conn.execute("SELECT * FROM staff_users WHERE id = ?",
                       (staff_id,)).fetchone()
    if not row:
        raise StaffError("Staff user not found.")
    if not active and acting_staff_id == staff_id:
        raise StaffError("You cannot deactivate your own account.")
    if not active and row["role"] == "owner":
        owners = conn.execute(
            "SELECT COUNT(*) n FROM staff_users WHERE role='owner' AND active=1"
        ).fetchone()["n"]
        if owners <= 1:
            raise StaffError("Cannot deactivate the last active owner.")
    conn.execute("UPDATE staff_users SET active = ? WHERE id = ?",
                 (1 if active else 0, staff_id))
    conn.commit()
    return _public(conn.execute(
        "SELECT * FROM staff_users WHERE id = ?", (staff_id,)).fetchone())


def reset_password(conn, staff_id, new_password):
    if len(str(new_password or "")) < 8:
        raise StaffError("Password must be at least 8 characters.")
    row = conn.execute("SELECT * FROM staff_users WHERE id = ?",
                       (staff_id,)).fetchone()
    if not row:
        raise StaffError("Staff user not found.")
    conn.execute("UPDATE staff_users SET password_hash = ? WHERE id = ?",
                 (generate_password_hash(str(new_password)), staff_id))
    conn.commit()
    return _public(conn.execute(
        "SELECT * FROM staff_users WHERE id = ?", (staff_id,)).fetchone())
