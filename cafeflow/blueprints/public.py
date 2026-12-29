"""Public website + customer APIs. Behaviour-compatible with the old
stdlib server: same paths, JSON shapes and status codes."""
import os
import time
from datetime import date, timedelta

from flask import (Blueprint, Response, current_app, jsonify, request,
                   send_from_directory)

import banner_designer
import core
import messaging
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
    import ai_providers
    resp = jsonify({"ok": True, "customers": n, "demo": True,
                    "backend": "flask",
                    "ai": ai_providers.provider_status(
                        ai_providers.settings_from_config(current_app.config))})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/cafe")
def cafe():
    db = get_db()
    import coupons as coupon_svc
    import orders as order_svc
    coupon_svc.ensure_coupon_schema(db)
    hl = coupon_svc.active_highlight(db)
    offers_map = coupon_svc.active_dish_offers(db)
    db_items = {m["name"]: m for m in coupon_svc.menu_items(db)}
    menu = []
    for m in core.MENU:
        row = db_items.get(m["item"])
        d = dict(m)
        if row:
            eff = coupon_svc.effective_item(db, row, offers_map, hl)
            d.update({"id": eff["id"],
                      "price": eff["price_paise"] / 100,
                      "price_paise": eff["price_paise"],
                      "original_price": eff["original_price_paise"] / 100,
                      "original_price_paise": eff["original_price_paise"],
                      "offer_price_paise": eff["offer_price_paise"],
                      "highlighted": eff["highlighted"],
                      "highlight_badge": eff["highlight_badge"]})
        menu.append(d)
    # Highlighted dish first in its chapter listing order overall.
    menu.sort(key=lambda d: (0 if d.get("highlighted") else 1,))
    highlight = None
    if hl:
        highlight = dict(hl)
        if highlight.get("item"):
            highlight["item"] = dict(highlight["item"])
            highlight["item"]["img"] = order_svc.photo_cdn_url(
                highlight["item"].get("img"))
            highlight["item"]["price_rupees"] = \
                highlight["item"]["price_paise"] / 100
            highlight["item"]["original_price_rupees"] = \
                highlight["item"]["original_price_paise"] / 100
    return jsonify({"cafe": core.CAFE_INFO, "menu": menu,
                    "highlight": highlight,
                    "booking_policy": {
                        "window_days": core.BOOKING_WINDOW_DAYS,
                        "token_small_paise": int(core.get_setting(db, "token_small_paise")),
                        "token_large_paise": int(core.get_setting(db, "token_large_paise"))},
                    "welcome_coupon": core.welcome_settings(db),
                    "offers": core.list_public_offers(db),
                    "sale": coupon_svc.sale_feed(db),
                    "time_slots": core.TIME_SLOTS})


@bp.get("/api/theme")
def theme():
    """Active festival theme pack (auto-reverts after end date, IST)."""
    return jsonify({"theme": theme_svc.active_theme(get_db())})


@bp.get("/api/banner")
def banner():
    """Live AI-designed banner (auto-expires after end date, IST).
    Shown on homepage + QR ordering screen. Short cache; the SVG itself
    is served cached-static below."""
    resp = jsonify({"banner": banner_designer.active_banner(get_db())})
    resp.headers["Cache-Control"] = "public, max-age=60"
    return resp


@bp.get("/api/banner/<int:template_id>.svg")
def banner_svg(template_id):
    """Cached-static banner SVG (ETag + 5-min cache). Only published,
    in-date banners are public."""
    import hashlib
    active = banner_designer.active_banner(get_db())
    if not active or active["id"] != template_id:
        return error("Banner not live.", 404)
    svg = active["svg"]
    etag = hashlib.sha256(svg.encode()).hexdigest()[:32]
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304)
    resp = Response(svg, mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "public, max-age=300"
    resp.headers["ETag"] = etag
    return resp


@bp.get("/api/offers")
def offers():
    import coupons as coupon_svc
    db = get_db()
    sale = coupon_svc.sale_feed(db)
    return jsonify({"offers": sale["coupons"],
                    "dish_offers": sale["dish_offers"],
                    "sale": sale})


@bp.get("/api/availability")
def availability():
    d = request.args.get("date") or core.today().isoformat()
    try:
        dd = date.fromisoformat(d)
    except ValueError:
        return error("Date must be YYYY-MM-DD.", 400)
    if dd > core.today() + timedelta(days=core.BOOKING_WINDOW_DAYS):
        return error("Bookings open 7 days ahead. Please pick a date "
                     "within the next 7 days.", 400)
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
    deposit_paid = False  # never trust client claim; token paid via pay-token
    token_amount = 0
    try:
        _d = date.fromisoformat(str(data.get("date")))
        if _d > core.today():
            token_amount = core.token_amount_for(
                get_db(), int(data.get("party_size") or 2))
    except (TypeError, ValueError):
        pass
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
            token_amount_paise=token_amount,
            messaging_settings=messaging.settings_from_config(cfg),
            expose_demo_code=bool(cfg.get("DEMO_MODE")),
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


@bp.post("/api/reservations/<int:reservation_id>/pay-token")
def pay_token(reservation_id):
    """Future-date token: Razorpay when keys set, labelled mock otherwise.
    Body: {method: "mock"} or {razorpay_order_id, razorpay_payment_id,
    razorpay_signature} or {action: "create_order"}."""
    from flask import session as flask_session
    if not flask_session.get("customer_id"):
        return error("Please sign in with your phone first.", 401,
                     auth_required=True)
    import payments as pay_svc
    data = json_body(request)
    db = get_db()
    row = db.execute("SELECT * FROM reservations WHERE id=?",
                     (reservation_id,)).fetchone()
    if not row or row["phone"] != flask_session.get("customer_phone"):
        return error("Reservation not found.", 404)
    settings = pay_svc.settings_from_config(current_app.config)
    enabled = pay_svc.is_enabled(settings)
    allow_mock = bool(current_app.config.get("DEMO_MODE")) and not enabled
    if data.get("action") == "create_order":
        if not enabled:
            if not allow_mock:
                return error("Online payment is not configured. "
                             "Please call the cafe.", 503)
            return jsonify({"mock": True,
                            "amount_paise": row["token_amount_paise"]})
        client = pay_svc.client_from_settings(settings)
        try:
            order = client.create_order(
                row["token_amount_paise"], f"token-{reservation_id}",
                notes={"cafeflow_reservation_id": str(reservation_id)})
        except pay_svc.PaymentError as e:
            return error(str(e), 502)
        # Bind gateway order -> THIS reservation + amount server-side.
        # Verification below requires this exact binding, so a payment
        # made for another booking cannot confirm this one.
        import checkout as _co  # noqa: F401  (schema owner)
        existing = db.execute(
            """SELECT id FROM checkout_payments
               WHERE reservation_id=? AND purpose='reservation_token'
                 AND status IN ('created','authorized','failed')
               ORDER BY id DESC LIMIT 1""", (reservation_id,)).fetchone()
        if existing:
            db.execute(
                """UPDATE checkout_payments SET gateway_order_id=?,
                   provider='razorpay', status='created',
                   amount_paise=?, token_amount_paise=? WHERE id=?""",
                (order["id"], row["token_amount_paise"],
                 row["token_amount_paise"], existing["id"]))
        else:
            db.execute(
                """INSERT INTO checkout_payments(purpose,reservation_id,phone,
                   token_amount_paise,food_amount_paise,amount_paise,status,
                   provider,gateway_order_id,idempotency_key,created_at)
                   VALUES('reservation_token',?,?,?,0,?,'created','razorpay',
                          ?,?,?)""",
                (reservation_id, row["phone"], row["token_amount_paise"],
                 row["token_amount_paise"], order["id"],
                 f"token-order-{reservation_id}-{order['id']}", core._now()))
        db.commit()
        return jsonify({"mock": False, "key_id": settings["key_id"],
                        "razorpay_order_id": order["id"],
                        "amount_paise": row["token_amount_paise"]})
    payment_id = None
    if enabled:
        bound = db.execute(
            """SELECT * FROM checkout_payments
               WHERE reservation_id=? AND gateway_order_id=?
                 AND amount_paise=? ORDER BY id DESC LIMIT 1""",
            (reservation_id, data.get("razorpay_order_id"),
             row["token_amount_paise"])).fetchone()
        if not bound:
            return error(
                "Payment does not match this booking. Please retry "
                "payment from this booking.", 400)
        if data.get("razorpay_payment_id") and db.execute(
                """SELECT 1 FROM checkout_payments
                   WHERE gateway_payment_id=? AND reservation_id<>?""",
                (data.get("razorpay_payment_id"), reservation_id)).fetchone():
            return error(
                "This payment has already confirmed another booking.", 400)
        if not pay_svc.verify_checkout_signature(
                data.get("razorpay_order_id"), data.get("razorpay_payment_id"),
                data.get("razorpay_signature"), settings["key_secret"]):
            db.execute("UPDATE checkout_payments SET status='failed' "
                       "WHERE id=?", (bound["id"],))
            db.commit()
            return error("Payment verification failed.", 400)
        payment_id = data.get("razorpay_payment_id")
        db.execute(
            """UPDATE checkout_payments SET status='captured',
               gateway_payment_id=?, paid_at=? WHERE id=?""",
            (payment_id, core._now(), bound["id"]))
        db.commit()
    elif data.get("method") != "mock" or not allow_mock:
        return error("Demo mock payment is disabled. Please pay online.", 400)
    else:
        payment_id = f"mock-token-{reservation_id}"
    try:
        return jsonify(core.pay_reservation_token(db, reservation_id, payment_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/api/checkout/coupon-preview")
def checkout_coupon_preview():
    """Live reservation pre-order pricing for the signed-in customer.
    Read-only and hold-free; create_checkout prices through the same
    shared function, so preview and payable amounts match exactly."""
    from flask import session as flask_session
    if not flask_session.get("customer_id"):
        return error("Please sign in with your phone to check a coupon.",
                     401, auth_required=True)
    if rate_limited(f"coupon-preview:{client_ip()}", 120, 3600):
        return error("Too many coupon checks. Please wait a moment.", 429)
    import checkout as checkout_svc
    data = json_body(request)
    try:
        return jsonify(checkout_svc.preview_food_coupon(
            get_db(), flask_session.get("customer_phone"),
            flask_session.get("customer_id"), data.get("items"),
            coupon_code=data.get("coupon_code"),
            coupon_codes=data.get("coupon_codes"),
            gst_rate=current_app.config["GST_RATE"]))
    except checkout_svc.CheckoutError as e:
        return error(str(e), e.status)


@bp.post("/api/checkout/reservation")
def checkout_reservation():
    """Table + optional pre-order food, ONE payment, 10-min seat hold."""
    from flask import session as flask_session
    if not flask_session.get("customer_id"):
        return error("Please sign in with your phone to reserve a table.",
                     401, auth_required=True)
    data = json_body(request)
    if data.get("website") or data.get("company_url"):
        return error("Reservation could not be processed.", 400)
    import checkout as checkout_svc
    import payments as pay_svc
    cfg = current_app.config
    settings = pay_svc.settings_from_config(cfg)
    try:
        result, created = checkout_svc.create_checkout(
            get_db(), data.get("name"),
            flask_session.get("customer_phone") or data.get("phone"),
            data.get("date"), data.get("time"), data.get("party_size"),
            table_code=data.get("table_code"), items=data.get("items"),
            coupon_code=data.get("coupon_code"),
            coupon_codes=data.get("coupon_codes"),
            idempotency_key=data.get("idempotency_key"),
            source_ip=client_ip(), free_party_cap=cfg["FREE_PARTY_CAP"],
            walkin_buffer_fraction=cfg["WALKIN_BUFFER_FRACTION"],
            gst_rate=cfg["GST_RATE"],
            razorpay_enabled=pay_svc.is_enabled(settings))
        result["mock_payment"] = not pay_svc.is_enabled(settings)
        return jsonify(result), 201 if created else 200
    except checkout_svc.CheckoutError as e:
        return error(str(e), e.status)
    except Exception as e:
        import orders as order_svc
        if isinstance(e, order_svc.OrderError):
            return error(str(e), 400)
        raise


@bp.post("/api/checkout/<int:checkout_id>/pay")
def checkout_pay(checkout_id):
    from flask import session as flask_session
    if not flask_session.get("customer_id"):
        return error("Please sign in with your phone first.", 401,
                     auth_required=True)
    import checkout as checkout_svc
    import payments as pay_svc
    data = json_body(request)
    try:
        return jsonify(checkout_svc.pay_checkout(
            get_db(), checkout_id, flask_session.get("customer_phone"),
            action=data.get("action"), method=data.get("method"),
            razorpay_order_id=data.get("razorpay_order_id"),
            razorpay_payment_id=data.get("razorpay_payment_id"),
            razorpay_signature=data.get("razorpay_signature"),
            settings=pay_svc.settings_from_config(current_app.config),
            allow_mock=bool(current_app.config.get("DEMO_MODE"))
            and not pay_svc.is_enabled(
                pay_svc.settings_from_config(current_app.config))))
    except checkout_svc.CheckoutError as e:
        return error(str(e), e.status)
    except pay_svc.PaymentError as e:
        return error(str(e), 502)


@bp.post("/api/reservations/<int:reservation_id>/confirm")
def confirm_reservation(reservation_id):
    from ..auth import current_staff
    data = json_body(request)
    allow_unpaid = bool(current_app.config.get("DEMO_MODE")
                        or current_staff())
    try:
        return jsonify(core.confirm_reservation(
            get_db(), reservation_id, data.get("confirm_code"),
            allow_unpaid_token=allow_unpaid))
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


@bp.post("/api/whatsapp/inbound")
def whatsapp_inbound():
    """Twilio inbound WhatsApp webhook: customer messages first, we reply
    free-form TwiML inside the 24h session window (no template/upgrade
    needed on the trial sender). Signature-validated when
    TWILIO_AUTH_TOKEN is configured."""
    import whatsapp_inbound as wa_in
    if rate_limited(f"wa-in:{client_ip()}", 120, 3600):
        return Response(wa_in.twiml("Too many messages — please call "
                                     "the cafe."), mimetype="text/xml")
    params = {k: v for k, v in request.form.items()}
    auth_token = current_app.config.get("TWILIO_AUTH_TOKEN", "")
    if auth_token:
        host = request.headers.get("X-Forwarded-Host") or request.host
        proto = request.headers.get("X-Forwarded-Proto", "https")
        urls = [request.url,
                f"{proto}://{host}{request.path}",
                f"https://{host}{request.path}",
                wa_in.SITE + request.path]
        if not wa_in.signature_valid(
                auth_token, urls, params,
                request.headers.get("X-Twilio-Signature", "")):
            return Response("Invalid signature", status=403,
                            mimetype="text/plain")
    xml = wa_in.handle_inbound(get_db(), params.get("From", ""),
                               params.get("Body", ""),
                               params.get("MessageSid", ""))
    return Response(xml, mimetype="text/xml")


@bp.post("/api/redeem")
def redeem():
    """Redeeming burns a customer's coupon: require the signed-in
    customer (phone must match session) or staff. Knowing a phone
    number + code is not enough."""
    from flask import session as flask_session
    from ..auth import current_staff
    data = json_body(request)
    phone = str(data.get("phone") or "").strip()
    if current_staff():
        pass  # staff may redeem at billing for the guest
    elif flask_session.get("customer_id"):
        session_phone = str(flask_session.get("customer_phone") or "")
        if phone and phone != session_phone:
            return error(
                "You can only redeem coupons for your own phone number.",
                403)
        phone = session_phone
    else:
        return error(
            "Please sign in with your phone to redeem a coupon.",
            401, auth_required=True)
    try:
        return jsonify(core.redeem_coupon(
            get_db(), data.get("coupon_code"), phone))
    except core.RedemptionError as e:
        return error(str(e), 400)
