"""QR ordering APIs (customer-facing). Frontend page is Phase B3."""
from flask import Blueprint, current_app, jsonify, request

import orders as svc
from ..auth import client_ip, rate_limited
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("orders", __name__, url_prefix="/api/order")


@bp.get("/menu")
def menu():
    return jsonify(svc.order_menu(get_db()))


@bp.get("/demo-tables")
def demo_tables():
    # Demo picker only. A real cafe sets CAFEFLOW_DEMO_MODE=0 and table
    # tokens exist solely on printed QR codes.
    if not current_app.config.get("DEMO_MODE"):
        return error("Not found", 404)
    return jsonify(svc.demo_tables(get_db()))


@bp.post("/service-request")
def service_request():
    if rate_limited(f"service:{client_ip()}", 60, 3600):
        return error("Too many requests. Please ask staff for help.", 429)
    data = json_body(request)
    try:
        req, created = svc.create_service_request(
            get_db(), data.get("session_id"), data.get("kind"))
        return jsonify(req), 201 if created else 200
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.post("/session")
def open_session():
    if rate_limited(f"session:{client_ip()}", 30, 3600):
        return error("Too many attempts. Please ask staff for help.", 429)
    data = json_body(request)
    try:
        return jsonify(svc.open_session(
            get_db(), data.get("table_label"), data.get("token"),
            data.get("name"), data.get("phone"),
            consent=bool(data.get("consent")))), 201
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.post("/orders")
def place_order():
    if rate_limited(f"order:{client_ip()}", 60, 3600):
        return error("Too many orders. Please ask staff for help.", 429)
    data = json_body(request)
    try:
        order, created = svc.place_order(
            get_db(), data.get("session_id"), data.get("items"),
            data.get("payment_method"), data.get("idempotency_key"),
            coupon_code=data.get("coupon_code"),
            gst_rate=current_app.config["GST_RATE"],
        )
        return jsonify(order), 201 if created else 200
    except svc.OrderConflictError as e:
        return error(str(e), 409)
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.get("/orders/<int:order_id>/status")
def order_status(order_id):
    try:
        return jsonify(svc.order_status(
            get_db(), order_id, request.args.get("session_id")))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
