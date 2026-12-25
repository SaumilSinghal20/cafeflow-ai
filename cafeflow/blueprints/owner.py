"""Owner dashboard APIs (session-authenticated)."""
from flask import Blueprint, jsonify, request, session

import core
import orders as order_svc
from ..auth import check_owner_credentials, client_ip, owner_required, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("owner", __name__, url_prefix="/api/owner")


@bp.post("/login")
def login():
    if rate_limited(f"login:{client_ip()}", 20, 3600):
        return error("Too many login attempts. Try again later.", 429)
    data = json_body(request)
    if check_owner_credentials(data.get("username"), data.get("password")):
        session["owner"] = True
        return jsonify({"ok": True})
    return error("Invalid demo credentials.", 401)


@bp.post("/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@bp.get("/metrics")
@owner_required
def metrics():
    return jsonify(core.owner_metrics(get_db()))


@bp.get("/reservations")
@owner_required
def reservations():
    return jsonify({"reservations": core.recent_reservations(get_db(), 50)})


@bp.get("/feedback")
@owner_required
def feedback():
    return jsonify({"feedback": core.recent_feedback(get_db(), 50)})


@bp.get("/inactive")
@owner_required
def inactive():
    days = request.args.get("days", 45, type=int)
    limit = request.args.get("limit", 50, type=int)
    return jsonify(core.inactive_customers(get_db(), days, limit=limit))


@bp.get("/messages")
@owner_required
def messages():
    rows = get_db().execute(
        "SELECT * FROM message_log ORDER BY id DESC LIMIT 50").fetchall()
    return jsonify({"messages": [dict(r) for r in rows],
                    "note": "Mock WhatsApp log — nothing was really sent."})


@bp.post("/ask")
@owner_required
def ask():
    try:
        return jsonify(core.answer_owner_query(get_db(), json_body(request).get("query")))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/parse")
@owner_required
def banner_parse():
    try:
        return jsonify(core.parse_offer_prompt(json_body(request).get("prompt")))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/publish")
@owner_required
def banner_publish():
    data = json_body(request)
    try:
        return jsonify(core.publish_banner_offer(
            get_db(), data.get("prompt"), data.get("coupon_code"),
            data.get("per_customer_limit", 1))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/campaigns")
@owner_required
def campaigns():
    data = json_body(request)
    try:
        return jsonify(core.create_inactive_campaign(
            get_db(), data.get("name") or "We miss you",
            data.get("inactive_days", 45), data.get("coupon_code"),
            data.get("discount_percent", 20), data.get("valid_days", 14),
            data.get("max_recipients", 500))), 201
    except ValueError as e:
        return error(str(e), 400)


# ------------------------------------------------------------- B2 additions
@bp.get("/orders")
@owner_required
def orders_summary():
    return jsonify(order_svc.owner_orders_summary(get_db()))


@bp.get("/tables")
@owner_required
def tables():
    return jsonify({"tables": order_svc.list_tables(get_db(), include_tokens=True)})


# ------------------------------------------------- anti-prank owner tools
@bp.get("/reservations/suspicious")
@owner_required
def suspicious():
    return jsonify(core.suspicious_reservation_sources(get_db()))


@bp.post("/reservations/<int:reservation_id>/no-show")
@owner_required
def no_show(reservation_id):
    try:
        return jsonify(core.mark_no_show(get_db(), reservation_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/reservations/cancel-source")
@owner_required
def cancel_source():
    data = json_body(request)
    try:
        return jsonify(core.cancel_reservations_from_source(
            get_db(), phone=data.get("phone"), source_ip=data.get("source_ip")))
    except ValueError as e:
        return error(str(e), 400)
