"""Owner session auth + simple in-memory rate limiting.

Demo: single owner account, signed-cookie session (works across gunicorn
workers/restarts, unlike the old in-memory token set). B4 adds staff_users
with roles; @owner_required is the single place that change lands.
Rate limiter is per-process memory — honest demo limit; production uses
Flask-Limiter + Redis (see FLASK_BACKEND.md).
"""
import hmac
import time
from collections import defaultdict, deque
from functools import wraps

from flask import current_app, request, session
from werkzeug.security import check_password_hash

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


def check_owner_credentials(username, password):
    cfg = current_app.config
    if not hmac.compare_digest(str(username or ""), cfg["OWNER_USERNAME"]):
        return False
    if cfg["OWNER_PASSWORD_HASH"]:
        return check_password_hash(cfg["OWNER_PASSWORD_HASH"], str(password or ""))
    return hmac.compare_digest(str(password or ""), cfg["OWNER_PASSWORD"])


def owner_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("owner"):
            return error("Owner login required.", 401)
        return view(*args, **kwargs)
    return wrapped


def client_ip():
    # Render sits behind a proxy; first X-Forwarded-For entry is the client.
    fwd = request.headers.get("X-Forwarded-For", "")
    return fwd.split(",")[0].strip() if fwd else (request.remote_addr or "unknown")
