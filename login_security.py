"""Staff login hardening: failed-login lockout, audit log, server-side
session revocation. DB-backed so lockouts/sessions survive restarts and
work across workers (unlike the in-memory rate limiter in auth.py).

Policy (configurable): 5 failures within 15 min for a username+IP pair
locks that pair for 15 min; repeat lockouts without an intervening
success double the lock (15 -> 30 -> 60 ... capped 4h). A successful
login resets the pair completely. Customer OTP verify failures use the
same machinery with username 'otp:<phone>'.
"""
import secrets
import time

import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS login_audit (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    ip TEXT NOT NULL,
    event TEXT NOT NULL CHECK (event IN ('success','failure','lockout','locked_attempt','logout','password_change')),
    detail TEXT,
    created_at TEXT NOT NULL,
    created_epoch REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_audit_time ON login_audit(created_epoch);
CREATE TABLE IF NOT EXISTS login_lockouts (
    username TEXT NOT NULL,
    ip TEXT NOT NULL,
    fail_count INTEGER NOT NULL DEFAULT 0,
    window_start REAL NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    lockout_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (username, ip)
);
CREATE TABLE IF NOT EXISTS staff_sessions (
    sid TEXT PRIMARY KEY,
    staff_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    created_epoch REAL NOT NULL,
    expires_epoch REAL NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_staff_sessions_staff ON staff_sessions(staff_id);
"""

MAX_LOCK_SECONDS = 4 * 3600


def ensure_schema(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def _norm(username):
    return str(username or "").strip().lower()[:64] or "(blank)"


def audit(conn, username, ip, event, detail=None, now=None):
    now = time.time() if now is None else now
    ensure_schema(conn)
    conn.execute(
        "INSERT INTO login_audit (username, ip, event, detail, created_at,"
        " created_epoch) VALUES (?, ?, ?, ?, ?, ?)",
        (_norm(username), str(ip or "unknown")[:64], event,
         (detail or "")[:200] or None, core._now(), now))
    conn.commit()


def locked_retry_after(conn, username, ip, now=None):
    """Seconds until this username+IP may try again, 0 if not locked."""
    now = time.time() if now is None else now
    ensure_schema(conn)
    row = conn.execute(
        "SELECT locked_until FROM login_lockouts WHERE username=? AND ip=?",
        (_norm(username), str(ip or "unknown"))).fetchone()
    if row and row["locked_until"] > now:
        return int(row["locked_until"] - now) + 1
    return 0


def record_failure(conn, username, ip, max_failures=5, window_minutes=15,
                   lockout_minutes=15, now=None, audit_event=True):
    """Count a failure; returns (locked: bool, retry_after_seconds)."""
    now = time.time() if now is None else now
    username, ip = _norm(username), str(ip or "unknown")
    ensure_schema(conn)
    row = conn.execute(
        "SELECT * FROM login_lockouts WHERE username=? AND ip=?",
        (username, ip)).fetchone()
    fail_count = row["fail_count"] if row else 0
    window_start = row["window_start"] if row else now
    lockout_count = row["lockout_count"] if row else 0
    locked_until = row["locked_until"] if row else 0
    if locked_until > now:  # already locked; don't extend on hammering
        audit(conn, username, ip, "locked_attempt", now=now)
        return True, int(locked_until - now) + 1
    if now - window_start > window_minutes * 60:
        fail_count, window_start = 0, now
    fail_count += 1
    locked = fail_count >= max_failures
    if locked:
        duration = min(lockout_minutes * 60 * (2 ** lockout_count),
                       MAX_LOCK_SECONDS)
        locked_until = now + duration
        lockout_count += 1
        fail_count, window_start = 0, now
    conn.execute(
        """INSERT INTO login_lockouts (username, ip, fail_count, window_start,
             locked_until, lockout_count, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(username, ip) DO UPDATE SET fail_count=excluded.fail_count,
             window_start=excluded.window_start, locked_until=excluded.locked_until,
             lockout_count=excluded.lockout_count, updated_at=excluded.updated_at""",
        (username, ip, fail_count, window_start, locked_until,
         lockout_count, core._now()))
    conn.commit()
    if audit_event or locked:
        audit(conn, username, ip, "lockout" if locked else "failure",
              f"locked {int((locked_until - now) // 60)} min" if locked else None,
              now=now)
    return locked, (int(locked_until - now) + 1) if locked else 0


def record_success(conn, username, ip, now=None, audit_event=True):
    now = time.time() if now is None else now
    ensure_schema(conn)
    conn.execute("DELETE FROM login_lockouts WHERE username=? AND ip=?",
                 (_norm(username), str(ip or "unknown")))
    conn.commit()
    if audit_event:
        audit(conn, username, ip, "success", now=now)


def security_status(conn, limit=50, now=None):
    now = time.time() if now is None else now
    ensure_schema(conn)
    recent = [dict(r) for r in conn.execute(
        "SELECT username, ip, event, detail, created_at FROM login_audit"
        " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    failures_hour = conn.execute(
        "SELECT COUNT(*) n FROM login_audit WHERE event IN"
        " ('failure','lockout','locked_attempt') AND created_epoch > ?",
        (now - 3600,)).fetchone()["n"]
    lockouts_hour = conn.execute(
        "SELECT COUNT(*) n FROM login_audit WHERE event='lockout'"
        " AND created_epoch > ?", (now - 3600,)).fetchone()["n"]
    active = [dict(r) for r in conn.execute(
        "SELECT username, ip, lockout_count, locked_until FROM login_lockouts"
        " WHERE locked_until > ?", (now,)).fetchall()]
    for a in active:
        a["retry_after_seconds"] = int(a.pop("locked_until") - now) + 1
    return {
        "recent": recent,
        "failures_last_hour": failures_hour,
        "lockouts_last_hour": lockouts_hour,
        "active_lockouts": active,
        "alert": bool(lockouts_hour or failures_hour > 10),
    }


# ---- server-side staff sessions (logout / password change revoke) ----

def create_session(conn, staff_id, username, ttl_hours=12, now=None):
    now = time.time() if now is None else now
    ensure_schema(conn)
    sid = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO staff_sessions (sid, staff_id, username, created_epoch,"
        " expires_epoch) VALUES (?, ?, ?, ?, ?)",
        (sid, staff_id, username, now, now + ttl_hours * 3600))
    conn.commit()
    return sid


def session_valid(conn, sid, now=None):
    if not sid:
        return False
    now = time.time() if now is None else now
    try:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT expires_epoch, revoked_at FROM staff_sessions WHERE sid=?",
            (sid,)).fetchone()
    except Exception:
        return False
    return bool(row and not row["revoked_at"] and row["expires_epoch"] > now)


def revoke_session(conn, sid):
    if sid:
        ensure_schema(conn)
        conn.execute(
            "UPDATE staff_sessions SET revoked_at=? WHERE sid=? AND"
            " revoked_at IS NULL", (core._now(), sid))
        conn.commit()


def revoke_staff_sessions(conn, staff_id, keep_sid=None):
    ensure_schema(conn)
    conn.execute(
        "UPDATE staff_sessions SET revoked_at=? WHERE staff_id=? AND"
        " revoked_at IS NULL AND sid != ?",
        (core._now(), staff_id, keep_sid or ""))
    conn.commit()
