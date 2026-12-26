"""Staff login/logout/me (B4 roles). /api/owner/login remains as alias."""
from flask import Blueprint, current_app, jsonify, request

import staff as staff_svc
from ..auth import client_ip, current_staff, login_staff, logout_staff, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("staff", __name__, url_prefix="/api/staff")


@bp.post("/login")
def login():
    if rate_limited(f"staff-login:{client_ip()}:{current_app.config.get('DB_PATH','')}", current_app.config.get("RATE_STAFF_LOGIN_PER_HOUR", 20), 3600):
        return error("Too many login attempts. Try again later.", 429)
    data = json_body(request)
    user = staff_svc.authenticate(
        get_db(), data.get("username"), data.get("password"))
    if not user:
        return error("Invalid username or password.", 401)
    login_staff(user)
    return jsonify({"ok": True, "staff": user})


@bp.post("/logout")
def logout():
    logout_staff()
    return jsonify({"ok": True})


@bp.get("/me")
def me():
    staff = current_staff()
    if not staff:
        return error("Staff login required.", 401)
    return jsonify({"staff": staff})
