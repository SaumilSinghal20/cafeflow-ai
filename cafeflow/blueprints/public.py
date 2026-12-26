"""Public website + customer APIs. Behaviour-compatible with the old
stdlib server: same paths, JSON shapes and status codes."""
import os
import time
from datetime import date

from flask import Blueprint, current_app, jsonify, request, send_from_directory

import core
import themes as theme_svc
from ..auth import client_ip, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("public", __name__)
STATIC = os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), "static")


@bp.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@bp.get("/admin")
def admin_page():
    return send_from_directory(STATIC, "admin.html")


@bp.get("/order")
def order_page():
    return send_from_directory(STATIC, "order.html")


@bp.get("/kitchen")
def kitchen_page():
    return send_from_directory(STATIC, "kitchen.html")


@bp.get("/counter")
def counter_page():
    return send_from_directory(STATIC, "counter.html")


@bp.get("/<path:path>")
def static_files(path):
    full = os.path.normpath(os.path.join(STATIC, path))
    if full.startswith(STATIC) and os.path.isfile(full):
        return send_from_directory(STATIC, path)
    return error("Not found", 404)


@bp.get("/api/health")
def health():
    n = get_db().execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
    return jsonify({"ok": True, "customers": n, "demo": True, "backend": "flask"})


@bp.get("/api/cafe")
def cafe():
    return jsonify({"cafe": core.CAFE_INFO, "menu": core.MENU,
                    "offers": core.list_public_offers(get_db()),
                    "time_slots": core.TIME_SLOTS})


@bp.get("/api/theme")
def theme():
    """Active festival theme pack (auto-reverts after end date, IST)."""
    return jsonify({"theme": theme_svc.active_theme(get_db())})


@bp.get("/api/offers")
def offers():
    return jsonify({"offers": core.list_public_offers(get_db())})


@bp.get("/api/availability")
def availability():
    d = request.args.get("date") or core.today().isoformat()
    table = request.args.get("table")
    return jsonify({"date": d, "table": table,
                    "slots": core.slot_availability(get_db(), d, table),
                    "tables_available": core.tables_available_on(get_db(), d),
                    "tables_total": len(core.TABLE_CODES)})


@bp.post("/api/reservations")
def create_reservation():
    # Booking requires a verified phone (customer sign-in). The verified
    # phone IS the anti-prank confirmation, so authenticated bookings
    # confirm immediately — no separate hold code.
    from flask import session as flask_session
    data = json_body(request)
    # Honeypot: bots fill hidden fields humans never see.
    if data.get("website") or data.get("company_url"):
        return error("Reservation could not be processed.", 400)
    # Timing check: a form submitted <2s after render is almost surely a bot.
    started = data.get("form_started_at")
    if isinstance(started, (int, float)) and started > 0:
        if time.time() * 1000 - started < 2000:
            return error("Please take a moment and try again.", 400)
    if not flask_session.get("customer_id"):
        return error("Please sign in with your phone to reserve a table.",
                     401, auth_required=True)
    data["phone"] = flask_session.get("customer_phone") or data.get("phone")
    ip = client_ip()
    phone = str(data.get("phone") or "").strip()
    cfg_limits = current_app.config
    if rate_limited(f"res-ip:{ip}", cfg_limits["RATE_RES_IP_PER_HOUR"], 3600) or \
            (phone and rate_limited(f"res-phone:{phone}",
                                    cfg_limits["RATE_RES_PHONE_PER_HOUR"], 3600)):
        return error("Too many reservation attempts. Please call the cafe.", 429)

    cfg = current_app.config
    # Peak deposit rule (config-gated; off in demo): weekend evening 5+ guests.
    deposit_paid = bool(data.get("deposit_paid"))
    if cfg["PEAK_DEPOSIT_ENABLED"] and not deposit_paid:
        try:
            d = date.fromisoformat(str(data.get("date")))
            party = int(data.get("party_size") or 0)
            if d.weekday() >= 5 and str(data.get("time")) >= "18:00" and party >= 5:
                return error(
                    "Weekend-evening tables for 5+ guests need a refundable "
                    "token deposit, adjusted in your bill.",
                    402, deposit_required=True, deposit_amount_paise=30000)
        except (TypeError, ValueError):
            pass  # core validation below reports the real problem
    try:
        r = core.create_reservation(
            get_db(), data.get("name"), phone, data.get("date"),
            data.get("time"), data.get("party_size"),
            source_ip=ip,
            hold_minutes=0,  # phone already verified by sign-in code
            free_party_cap=cfg["FREE_PARTY_CAP"],
            walkin_buffer_fraction=cfg["WALKIN_BUFFER_FRACTION"],
            deposit_paid=deposit_paid,
            table_code=data.get("table_code"),
        )
        return jsonify(r), 201
    except core.SlotFullError as e:
        return error(str(e), 409)
    except core.ReservationLimitError as e:
        return error(str(e), 409)
    except core.DepositRequiredError as e:
        return error(str(e), 402, deposit_required=True,
                     deposit_amount_paise=e.deposit_amount_paise)
    except (ValueError, TypeError) as e:
        return error(str(e), 400)


@bp.post("/api/reservations/<int:reservation_id>/confirm")
def confirm_reservation(reservation_id):
    data = json_body(request)
    try:
        return jsonify(core.confirm_reservation(
            get_db(), reservation_id, data.get("confirm_code")))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/api/feedback")
def feedback():
    data = json_body(request)
    try:
        return jsonify(core.add_feedback(
            get_db(), data.get("name"), data.get("phone"),
            data.get("rating"), data.get("comment"))), 201
    except (ValueError, TypeError) as e:
        return error(str(e), 400)


@bp.post("/api/chat")
def chat():
    if rate_limited(f"chat:{client_ip()}", 60, 3600):
        return error("Too many messages. Please call the cafe.", 429)
    data = json_body(request)
    return jsonify({"reply": core.chat_reply(get_db(), data.get("message"))})


@bp.post("/api/redeem")
def redeem():
    data = json_body(request)
    try:
        return jsonify(core.redeem_coupon(
            get_db(), data.get("coupon_code"), data.get("phone")))
    except core.RedemptionError as e:
        return error(str(e), 400)
