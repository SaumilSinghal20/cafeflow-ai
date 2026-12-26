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

from flask import request, session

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


def current_staff():
    """{'id','username','role'} from session, or None."""
    if session.get("staff_role"):
        return {"id": session.get("staff_id"),
                "username": session.get("staff_username"),
                "role": session.get("staff_role")}
    if session.get("owner"):  # pre-B4 cookie
        return {"id": None, "username": "owner", "role": "owner"}
    return None


def login_staff(staff_user):
    session["staff_id"] = staff_user["id"]
    session["staff_username"] = staff_user["username"]
    session["staff_role"] = staff_user["role"]
    session["owner"] = staff_user["role"] == "owner"


def logout_staff():
    for key in ("staff_id", "staff_username", "staff_role", "owner"):
        session.pop(key, None)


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
            return view(*args, **kwargs)
        return wrapped
    return decorator


def owner_required(view):
    return role_required("owner")(view)


def client_ip():
    # Render sits behind a proxy; first X-Forwarded-For entry is the client.
    fwd = request.headers.get("X-Forwarded-For", "")
    return fwd.split(",")[0].strip() if fwd else (request.remote_addr or "unknown")
