"""QR ordering APIs (customer-facing) + Razorpay payment endpoints (B4)."""
import json
from flask import Blueprint, current_app, jsonify, request

import orders as svc
import payments as payment_svc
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
    except svc.InvalidTableTokenError as e:
        demo = bool(current_app.config.get("DEMO_MODE"))
        return error(
            str(e), 400,
            invalid_table_qr=True,
            demo_mode=demo,
            recovery="pick_demo_table" if demo else "ask_staff",
            recovery_message=(
                "Demo link expired after a redeploy. Pick a demo table to "
                "load a fresh link." if demo else
                "Please rescan the QR code on your table, or ask staff "
                "for help."))
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.get("/payment-config")
def payment_config():
    settings = payment_svc.settings_from_config(current_app.config)
    enabled = payment_svc.is_enabled(settings)
    return jsonify({
        "razorpay_enabled": enabled,
        "key_id": settings["key_id"] if enabled else None,
        "mock_online_label": None if enabled else (
            "Demo payment — no real money. Configure Razorpay test keys "
            "to enable UPI/card."
            if current_app.config.get("DEMO_MODE") else
            "Online payment unavailable — please pay at the counter."),
    })


@bp.post("/coupon-preview")
def coupon_preview():
    """Live QR bill pricing. Read-only: validates the coupon and returns
    discount/GST/total from orders.price_cart, the same function used
    when the order is placed. Nothing is redeemed by previewing."""
    if rate_limited(f"coupon-preview:{client_ip()}", 120, 3600):
        return error("Too many coupon checks. Please wait a moment.", 429)
    data = json_body(request)
    try:
        return jsonify(svc.preview_order_coupon(
            get_db(), data.get("session_id"), data.get("items"),
            coupon_code=data.get("coupon_code"),
            coupon_codes=data.get("coupon_codes"),
            gst_rate=current_app.config["GST_RATE"]))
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
            coupon_codes=data.get("coupon_codes"),
            gst_rate=current_app.config["GST_RATE"],
            allow_mock=bool(current_app.config.get("DEMO_MODE"))
            and not payment_svc.is_enabled(
                payment_svc.settings_from_config(current_app.config)),
        )
        if data.get("payment_method") == "razorpay":
            settings = payment_svc.settings_from_config(current_app.config)
            client = payment_svc.client_from_settings(settings)
            if client is None:
                return error(
                    "Online payment is not configured. Please pay at the counter.",
                    503)
            try:
                order["checkout"] = payment_svc.attach_razorpay_order(
                    get_db(), order["id"], client)
            except payment_svc.PaymentError as e:
                return error(str(e), 502)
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


@bp.post("/payments/razorpay/verify")
def razorpay_verify():
    data = json_body(request)
    settings = payment_svc.settings_from_config(current_app.config)
    if not payment_svc.is_enabled(settings):
        return error("Online payment is not configured.", 503)
    # Session must own the order (same guard as order status).
    try:
        svc.order_status(get_db(), data.get("order_id"), data.get("session_id"))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    try:
        order = payment_svc.confirm_checkout(
            get_db(), data.get("order_id"), data.get("razorpay_order_id"),
            data.get("razorpay_payment_id"), data.get("razorpay_signature"),
            settings["key_secret"])
    except payment_svc.PaymentError as e:
        return error(str(e), 400)
    return jsonify({"ok": True, "order_id": order["id"],
                    "payment_status": order["payment_status"],
                    "status": order["status"]})


@bp.post("/payments/razorpay/webhook")
def razorpay_webhook():
    settings = payment_svc.settings_from_config(current_app.config)
    raw = request.get_data(cache=True) or b""
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not payment_svc.verify_webhook_signature(
            raw, signature, settings["webhook_secret"]):
        return error("Invalid webhook signature.", 400)
    try:
        payload = json.loads(raw.decode() or "{}")
    except (ValueError, UnicodeDecodeError):
        return error("Invalid webhook payload.", 400)
    event_id = (request.headers.get("x-razorpay-event-id")
                or payload.get("id")
                or f"{payload.get('event')}:"
                   f"{((payload.get('payload') or {}).get('payment') or {}).get('entity', {}).get('id')}")
    result = payment_svc.handle_webhook(get_db(), payload, str(event_id))
    return jsonify({"ok": True, **result})
