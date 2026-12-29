"""Staff session auth + role decorator + in-memory rate limiting.

B4: staff_users with roles (owner/manager/kitchen/cashier, see staff.py).
Session keys staff_id/staff_username/staff_role are separate from customer
keys; a customer session never unlocks staff endpoints (401). Wrong role
for an endpoint is 403. Legacy session["owner"] is honoured as owner for
back-compat with pre-B4 cookies.
Rate limiter is per-process memory — honest demo limit; production uses
Flask-Limiter + Redis (see FLASK_BACKEND.md).
"""
import time
from collections import defaultdict, deque
from functools import wraps

from flask import current_app, request, session

import login_security

from .errors import error

_hits = defaultdict(deque)


def rate_limited(key, limit, window_seconds):
    """True if `key` exceeded `limit` hits in the window (and records hit)."""
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - window_seconds:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def _clear_staff_session():
    for key in ("staff_id", "staff_username", "staff_role", "owner",
                "staff_sid", "staff_login_at", "must_change_password"):
        session.pop(key, None)


def current_staff():
    """{'id','username','role'} from session, or None.

    Staff sessions expire after STAFF_SESSION_HOURS (default 12h) and are
    validated server-side (staff_sessions table) so logout / password
    change / deactivation revoke them immediately. Legacy pre-B4 owner
    cookies are honoured only in demo mode.
    """
    if session.get("staff_role"):
        ttl = float(current_app.config.get("STAFF_SESSION_HOURS", 12)) * 3600
        login_at = session.get("staff_login_at") or 0
        sid = session.get("staff_sid")
        expired = (time.time() - login_at) > ttl
        revoked = False
        if sid:
            from .db import get_db
            revoked = not login_security.session_valid(get_db(), sid)
        elif not current_app.config.get("DEMO_MODE", True):
            revoked = True  # no server session outside demo
        if expired or revoked:
            _clear_staff_session()
            return None
        return {"id": session.get("staff_id"),
                "username": session.get("staff_username"),
                "role": session.get("staff_role"),
                "must_change_password": bool(session.get("must_change_password"))}
    if session.get("owner") and current_app.config.get("DEMO_MODE", True):
        return {"id": None, "username": "owner", "role": "owner",
                "must_change_password": False}
    return None


def login_staff(staff_user, conn=None, must_change_password=False):
    session["staff_id"] = staff_user["id"]
    session["staff_username"] = staff_user["username"]
    session["staff_role"] = staff_user["role"]
    session["owner"] = staff_user["role"] == "owner"
    session["staff_login_at"] = time.time()
    session["must_change_password"] = bool(must_change_password)
    if conn is not None:
        session["staff_sid"] = login_security.create_session(
            conn, staff_user["id"], staff_user["username"],
            ttl_hours=float(current_app.config.get("STAFF_SESSION_HOURS", 12)))


def logout_staff(conn=None):
    if conn is not None:
        login_security.revoke_session(conn, session.get("staff_sid"))
    _clear_staff_session()


def role_required(*roles):
    """Allow only the named staff roles. 401 if not staff-logged-in
    (including customer-only sessions), 403 if wrong role."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            staff = current_staff()
            if not staff:
                return error("Staff login required.", 401)
            if staff["role"] not in roles:
                return error(
                    f"Your role ({staff['role']}) cannot access this. "
                    f"Required: {', '.join(roles)}.", 403)
            if staff.get("must_change_password") and request.endpoint not in (
                    "staff.change_password", "staff.me", "staff.logout",
                    "owner.logout"):
                return error(
                    "Demo default password still in use. Change your "
                    "password to continue.", 403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def owner_required(view):
    return role_required("owner")(view)


def client_ip():
    """Rate-limit identity. X-Forwarded-For is caller-spoofable, so it is
    honoured only for the configured number of trusted proxy hops: each
    trusted proxy appends the address it saw, so the real client is the
    entry `hops` from the end. hops=0 (local) ignores the header."""
    hops = int(current_app.config.get("TRUSTED_PROXY_HOPS", 0) or 0)
    if hops > 0:
        parts = [p.strip() for p in
                 request.headers.get("X-Forwarded-For", "").split(",")
                 if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.remote_addr or "unknown"
