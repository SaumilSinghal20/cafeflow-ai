"""Customer phone auth + account APIs.

Session keys (customer_id/customer_phone) are separate from the owner flag;
the signed cookie is HttpOnly + SameSite=Lax (see config). Demo mode returns
the code as labelled demo_code so the flow is testable without WhatsApp;
production (CAFEFLOW_DEMO_MODE=0) never returns it.
"""
from flask import Blueprint, current_app, jsonify, request, session

import customer_auth as svc
import login_security
import messaging
from ..auth import client_ip, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("customer", __name__, url_prefix="/api/auth/customer")


def current_customer():
    cid = session.get("customer_id")
    if not cid:
        return None
    try:
        return svc.customer_profile(get_db(), cid)
    except svc.AuthError:
        return None


@bp.post("/request-code")
def request_code():
    data = json_body(request)
    phone = str(data.get("phone") or "")
    # OTP lockout parity: locked phone cannot request a fresh code to
    # bypass the wrong-attempt lockout.
    retry = login_security.locked_retry_after(
        get_db(), f"otp:{phone}", client_ip())
    if retry:
        return error(f"Too many wrong codes. Try again in "
                     f"{max(1, round(retry / 60))} minute(s).", 429)
    if rate_limited(f"auth-ip:{client_ip()}", current_app.config["RATE_AUTH_IP_PER_HOUR"], 3600) or \
            rate_limited(f"auth-phone:{phone}", current_app.config["RATE_AUTH_PHONE_PER_HOUR"], 3600):
        return error("Too many code requests. Try again in a while.", 429)
    try:
        r = svc.request_code(get_db(), phone,
                             messaging_settings=messaging.settings_from_config(current_app.config))
    except svc.AuthError as e:
        return error(str(e), 400)
    out = {"ok": True, "phone": r["phone"],
           "expires_in_minutes": r["expires_in_minutes"],
           "message": "Code sent on WhatsApp."}
    if current_app.config.get("DEMO_MODE"):
        out["demo_code"] = r["code"]
        out["message"] = ("Demo mode: code shown here because WhatsApp is mocked. "
                          "In production it only arrives on the customer's phone.")
    return jsonify(out)


@bp.post("/verify")
def verify():
    if rate_limited(f"auth-verify:{client_ip()}", current_app.config["RATE_AUTH_VERIFY_PER_HOUR"], 3600):
        return error("Too many attempts. Try again in a while.", 429)
    data = json_body(request)
    phone = str(data.get("phone") or "")
    retry = login_security.locked_retry_after(
        get_db(), f"otp:{phone}", client_ip())
    if retry:
        return error(f"Too many wrong codes. Try again in "
                     f"{max(1, round(retry / 60))} minute(s).", 429)
    try:
        profile = svc.verify_code(get_db(), phone,
                                  data.get("code"), name=data.get("name"))
    except svc.AuthError as e:
        if str(e).startswith("Wrong code"):
            locked, retry = login_security.record_failure(
                get_db(), f"otp:{phone}", client_ip(),
                max_failures=current_app.config.get("LOGIN_MAX_FAILURES", 5),
                window_minutes=current_app.config.get("LOGIN_WINDOW_MINUTES", 15),
                lockout_minutes=current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15))
            if locked:
                return error(f"Too many wrong codes. Try again in "
                             f"{max(1, round(retry / 60))} minute(s).", 429)
        return error(str(e), 400)
    login_security.record_success(get_db(), f"otp:{phone}", client_ip())
    session["customer_id"] = profile["id"]
    session["customer_phone"] = profile["phone"]
    session.permanent = True
    return jsonify({"ok": True, "customer": profile})


@bp.get("/me")
def me():
    profile = current_customer()
    if not profile:
        return error("Not signed in.", 401)
    return jsonify({"customer": profile})


@bp.post("/logout")
def logout():
    session.pop("customer_id", None)
    session.pop("customer_phone", None)
    return jsonify({"ok": True})


@bp.get("/reservations")
def reservations():
    profile = current_customer()
    if not profile:
        return error("Sign in to see your reservations.", 401)
    return jsonify(svc.my_reservations(get_db(), profile["id"], profile["phone"]))


@bp.post("/reservations/<int:reservation_id>/cancel")
def cancel_reservation(reservation_id):
    profile = current_customer()
    if not profile:
        return error("Sign in to manage your reservations.", 401)
    try:
        return jsonify(svc.cancel_my_reservation(
            get_db(), profile["id"], profile["phone"], reservation_id))
    except svc.AuthError as e:
        return error(str(e), 404)


@bp.get("/orders")
def orders():
    profile = current_customer()
    if not profile:
        return error("Sign in to see your orders.", 401)
    return jsonify(svc.my_orders(get_db(), profile["id"], profile["phone"]))


@bp.post("/consent")
def consent():
    profile = current_customer()
    if not profile:
        return error("Sign in first.", 401)
    data = json_body(request)
    return jsonify({"customer": svc.set_consent(
        get_db(), profile["id"], bool(data.get("consent")))})
