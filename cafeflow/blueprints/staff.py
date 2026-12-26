"""Staff login/logout/me (B4 roles) + login hardening.

/api/owner/login is an alias using the same handler. Failed logins are
tracked per username+IP in the DB: 5 failures/15min locks the pair for
15min (429 + retry_after_seconds), repeat lockouts double. Errors are
generic — never reveal whether the username exists. Every attempt is
audit-logged (login_security.login_audit).
"""
from flask import Blueprint, current_app, jsonify, request, session

import login_security
import staff as staff_svc
from ..auth import client_ip, current_staff, login_staff, logout_staff, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("staff", __name__, url_prefix="/api/staff")


def _lockout_response(retry_after):
    resp = error(
        f"Too many failed login attempts. Try again in "
        f"{max(1, round(retry_after / 60))} minute(s).", 429)
    body, status = resp
    body.headers["Retry-After"] = str(retry_after)
    return body, status


def do_staff_login():
    """Shared hardened login for /api/staff/login and /api/owner/login."""
    data = json_body(request)
    username = str(data.get("username") or "").strip().lower()
    ip = client_ip()
    db = get_db()
    retry = max(login_security.locked_retry_after(db, username, ip),
                login_security.locked_retry_after(db, username, "*"))
    if retry:
        login_security.audit(db, username, ip, "locked_attempt")
        return _lockout_response(retry)
    if rate_limited(f"staff-login:{ip}:{current_app.config.get('DB_PATH','')}",
                    current_app.config.get("RATE_STAFF_LOGIN_PER_HOUR", 20), 3600):
        return error("Too many login attempts. Try again later.", 429)
    user = staff_svc.authenticate(db, username, data.get("password"))
    if not user:
        locked, retry = login_security.record_failure(
            db, username, ip,
            max_failures=current_app.config.get("LOGIN_MAX_FAILURES", 5),
            window_minutes=current_app.config.get("LOGIN_WINDOW_MINUTES", 15),
            lockout_minutes=current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15))
        # Aggregate across IPs so rotating IPs cannot bypass the pair lock.
        agg_locked, agg_retry = login_security.record_failure(
            db, username, "*",
            max_failures=current_app.config.get(
                "LOGIN_USERNAME_MAX_FAILURES", 15),
            window_minutes=current_app.config.get("LOGIN_WINDOW_MINUTES", 15),
            lockout_minutes=current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15),
            audit_event=False)
        if locked or agg_locked:
            return _lockout_response(max(retry, agg_retry))
        return error("Invalid username or password.", 401)
    login_security.record_success(db, username, ip)
    login_security.record_success(db, username, "*", audit_event=False)
    must_change = (
        not current_app.config.get("DEMO_MODE", True)
        and str(data.get("password") or "")
        in current_app.config.get("DEMO_DEFAULT_PASSWORDS", set()))
    login_staff(user, conn=db, must_change_password=must_change)
    out = {"ok": True, "staff": user}
    if must_change:
        out["must_change_password"] = True
        out["warning"] = ("Demo default password still in use — change it "
                          "now; other admin actions are blocked until you do.")
    return jsonify(out)


@bp.post("/login")
def login():
    return do_staff_login()


@bp.post("/logout")
def logout():
    staff = current_staff()
    if staff:
        login_security.audit(get_db(), staff["username"], client_ip(), "logout")
    logout_staff(conn=get_db())
    return jsonify({"ok": True})


@bp.get("/me")
def me():
    staff = current_staff()
    if not staff:
        return error("Staff login required.", 401)
    return jsonify({"staff": staff,
                    "must_change_password": bool(staff.get("must_change_password"))})


@bp.post("/change-password")
def change_password():
    staff = current_staff()
    if not staff or not staff.get("id"):
        return error("Staff login required.", 401)
    data = json_body(request)
    db = get_db()
    # Verify current password (generic error, counts toward lockout).
    if not staff_svc.authenticate(db, staff["username"],
                                  data.get("current_password")):
        login_security.record_failure(
            db, staff["username"], client_ip(),
            max_failures=current_app.config.get("LOGIN_MAX_FAILURES", 5),
            window_minutes=current_app.config.get("LOGIN_WINDOW_MINUTES", 15),
            lockout_minutes=current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15))
        return error("Invalid username or password.", 401)
    new_password = str(data.get("new_password") or "")
    if len(new_password) < 10:
        return error("New password must be at least 10 characters.", 400)
    if new_password in current_app.config.get("DEMO_DEFAULT_PASSWORDS", set()):
        return error("Choose a password that is not a demo default.", 400)
    try:
        staff_svc.reset_password(db, staff["id"], new_password)
    except staff_svc.StaffError as e:
        return error(str(e), 400)
    session["must_change_password"] = False
    # Revoke every other session for this staff user.
    login_security.revoke_staff_sessions(
        db, staff["id"], keep_sid=session.get("staff_sid"))
    login_security.audit(db, staff["username"], client_ip(), "password_change")
    return jsonify({"ok": True})
