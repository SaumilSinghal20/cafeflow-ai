"""Owner/manager dashboard APIs (B4 role matrix).

owner   = everything
manager = operations (metrics, reservations, feedback, orders, tables,
          suspicious/no-show, dead-hours proposal, ask) — NOT campaigns,
          banners, theme, staff management, refunds, inactive/messages
kitchen/cashier never reach this blueprint (403).
"""
from flask import Blueprint, current_app, jsonify, request

import ai_providers
import banner_designer
import core
import coupons as coupon_svc
import data_assistant
import dead_hours
import messaging
import orders as order_svc
import payments as payment_svc
import staff as staff_svc
import themes as theme_svc
from ..auth import (client_ip, current_staff, login_staff, logout_staff,
                    owner_required, rate_limited, role_required)
from ..db import get_db
from ..errors import error, json_body

bp = Blueprint("owner", __name__, url_prefix="/api/owner")
OPS = role_required("owner", "manager")


@bp.post("/login")
def login():
    """Back-compat alias for /api/staff/login (any staff role)."""
    if rate_limited(f"login:{client_ip()}:{current_app.config.get('DB_PATH','')}", current_app.config.get("RATE_STAFF_LOGIN_PER_HOUR", 20), 3600):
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


@bp.get("/metrics")
@OPS
def metrics():
    return jsonify(core.owner_metrics(get_db()))


@bp.get("/settings")
@owner_required
def get_settings():
    db = get_db()
    return jsonify({"token_small_paise": int(core.get_setting(db, "token_small_paise")),
                    "token_large_paise": int(core.get_setting(db, "token_large_paise")),
                    "token_late_policy": core.get_setting(db, "token_late_policy"),
                    **core.welcome_settings(db)})


@bp.post("/settings")
@owner_required
def post_settings():
    from ..errors import json_body
    data = json_body(request)
    db = get_db()
    for key in ("token_small_paise", "token_large_paise"):
        if key in data:
            val = int(data[key])
            if val < 0 or val > 1000000:
                return error("Token amount out of range.", 400)
            core.set_setting(db, key, val)
    if data.get("token_late_policy") in ("kept", "credit"):
        core.set_setting(db, "token_late_policy", data["token_late_policy"])
    if "welcome_enabled" in data:
        core.set_setting(db, "welcome_enabled",
                         "1" if data["welcome_enabled"] else "0")
    if "welcome_percent" in data:
        val = int(data["welcome_percent"])
        if val < 0 or val > 90:
            return error("Welcome percent out of range.", 400)
        core.set_setting(db, "welcome_percent", val)
    if "welcome_cap_paise" in data:
        val = int(data["welcome_cap_paise"])
        if val < 0 or val > 1000000:
            return error("Welcome cap out of range.", 400)
        core.set_setting(db, "welcome_cap_paise", val)
    return get_settings()


@bp.post("/reservations/<int:reservation_id>/refund-token")
@OPS
def refund_token(reservation_id):
    """Owner/manager discretionary token refund (cashier/kitchen 403 via
    OPS role guard). Reason + audit log required."""
    import checkout as checkout_svc
    staff = current_staff() or {}
    settings = payment_svc.settings_from_config(current_app.config)
    client = payment_svc.client_from_settings(settings)
    try:
        return jsonify(checkout_svc.refund_token_discretionary(
            get_db(), reservation_id, staff.get("username") or "staff",
            staff.get("role") or "owner",
            json_body(request).get("reason"), razorpay_client=client))
    except checkout_svc.CheckoutError as e:
        return error(str(e), e.status)
    except payment_svc.PaymentError as e:
        return error(str(e), 502)


@bp.get("/payments")
@OPS
def payments_list():
    import checkout as checkout_svc
    return jsonify(checkout_svc.admin_payments(get_db()))


@bp.get("/reservations")
@OPS
def reservations():
    return jsonify({"reservations": core.recent_reservations(get_db(), 50)})


@bp.get("/feedback")
@OPS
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
    status = messaging.provider_status(
        messaging.settings_from_config(current_app.config))
    return jsonify({"messages": [dict(r) for r in rows],
                    "whatsapp": status,
                    "note": ("WhatsApp Cloud API configured."
                             if status["cloud_configured"] else
                             "Mock WhatsApp log — nothing was really sent.")})


@bp.get("/whatsapp/status")
@owner_required
def whatsapp_status():
    rows = get_db().execute(
        "SELECT id, channel, body, status, detail, created_at"
        " FROM message_log ORDER BY id DESC LIMIT 10").fetchall()
    return jsonify({
        "whatsapp": messaging.provider_status(
            messaging.settings_from_config(current_app.config)),
        "recent": [dict(r) for r in rows]})


@bp.post("/whatsapp/test")
@owner_required
def whatsapp_test():
    """Owner-only test send (rate limited). Mock logs; cloud sends to the
    entered number subject to the demo-recipient guard."""
    if rate_limited(f"wa-test:{client_ip()}", 10, 3600):
        return error("Too many test messages. Try again later.", 429)
    data = json_body(request)
    phone = "".join(ch for ch in str(data.get("phone") or "") if ch.isdigit())
    if len(phone) < 10:
        return error("Enter a valid phone number.", 400)
    db = get_db()
    result = messaging.send_message(
        db, phone,
        "Brew & Bean (CafeFlow demo): WhatsApp is connected. "
        "This is a test message from your owner dashboard.",
        settings=messaging.settings_from_config(current_app.config))
    db.commit()
    return jsonify({"ok": result["status"] in ("sent", "mock_sent"),
                    "result": result})


@bp.post("/ask")
@OPS
def ask():
    """AI Data Assistant: owner + manager (read-only). Manager always sees
    masked phones; only the owner can unmask via explicit phone lookup."""
    data = json_body(request)
    staff = current_staff() or {}
    try:
        return jsonify(data_assistant.answer(
            get_db(), data.get("query"), role=staff.get("role", "owner"),
            staff_username=staff.get("username"),
            settings=ai_providers.settings_from_config(current_app.config),
            limit=data.get("limit"), offset=data.get("offset")))
    except ValueError as e:
        return error(str(e), 400)


@bp.get("/ai/status")
@OPS
def ai_status():
    """Which AI providers are configured (booleans only, never keys)."""
    return jsonify(ai_providers.provider_status(
        ai_providers.settings_from_config(current_app.config)))


# ---------------------------------------------- AI banner/template designer
@bp.post("/banners/design/preview")
@owner_required
def banner_design_preview():
    data = json_body(request)
    try:
        return jsonify(banner_designer.design_preview(
            get_db(), data.get("prompt"),
            coupon_code=data.get("coupon_code"),
            per_customer_limit=data.get("per_customer_limit", 1),
            total_redemption_limit=data.get("total_redemption_limit"),
            created_by=(current_staff() or {}).get("username", "owner"),
            settings=ai_providers.settings_from_config(current_app.config),
            use_gemini=data.get("use_gemini", True),
            rules_override=data.get("coupon_rules") or data.get("rules"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/design/publish")
@owner_required
def banner_design_publish():
    data = json_body(request)
    try:
        return jsonify(banner_designer.publish_banner(
            get_db(), data.get("template_id"), data.get("coupon_code"),
            rules_override=data.get("coupon_rules") or data.get("rules")))
    except ValueError as e:
        return error(str(e), 400)


@bp.get("/banners/design/<int:template_id>/status")
@owner_required
def banner_design_status(template_id):
    """Poll async Groq/Gemini enrichment (instant preview came first)."""
    try:
        return jsonify(banner_designer.generation_status(get_db(), template_id))
    except ValueError as e:
        return error(str(e), 404)


@bp.get("/banners/design/history")
@owner_required
def banner_design_history():
    return jsonify(banner_designer.banner_history(get_db()))


@bp.post("/banners/design/<int:template_id>/unpublish")
@owner_required
def banner_design_unpublish(template_id):
    try:
        return jsonify(banner_designer.unpublish_banner(get_db(), template_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/design/<int:template_id>/rollback")
@owner_required
def banner_design_rollback(template_id):
    try:
        return jsonify(banner_designer.rollback_banner(get_db(), template_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/parse")
@owner_required
def banner_parse():
    try:
        return jsonify(core.parse_offer_prompt(
            json_body(request).get("prompt"), conn=get_db(),
            settings=ai_providers.settings_from_config(current_app.config)))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/publish")
@owner_required
def banner_publish():
    data = json_body(request)
    try:
        return jsonify(core.publish_banner_offer(
            get_db(), data.get("prompt"), data.get("coupon_code"),
            data.get("per_customer_limit", 1),
            rules_override=data.get("coupon_rules") or data.get("rules"),
            settings=ai_providers.settings_from_config(current_app.config),
            total_redemption_limit=data.get("total_redemption_limit"))), 201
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
            data.get("max_recipients", 500),
            messaging_settings=messaging.settings_from_config(current_app.config),
            rules_override=data.get("coupon_rules") or data.get("rules"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.get("/orders")
@OPS
def orders_summary():
    return jsonify(order_svc.owner_orders_summary(get_db()))


@bp.get("/tables")
@OPS
def tables():
    return jsonify({"tables": order_svc.list_tables(get_db(), include_tokens=True)})


@bp.get("/reservations/suspicious")
@OPS
def suspicious():
    return jsonify(core.suspicious_reservation_sources(get_db()))


@bp.post("/reservations/<int:reservation_id>/no-show")
@OPS
def no_show(reservation_id):
    try:
        return jsonify(core.mark_no_show(get_db(), reservation_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/reservations/cancel-source")
@OPS
def cancel_source():
    data = json_body(request)
    try:
        return jsonify(core.cancel_reservations_from_source(
            get_db(), phone=data.get("phone"), source_ip=data.get("source_ip")))
    except ValueError as e:
        return error(str(e), 400)


# ------------------------------------------------------------- B4 additions
@bp.get("/staff")
@owner_required
def staff_list():
    return jsonify(staff_svc.list_staff(get_db()))


@bp.post("/staff")
@owner_required
def staff_create():
    data = json_body(request)
    try:
        user = staff_svc.create_staff(
            get_db(), data.get("username"), data.get("password"),
            data.get("role"))
        return jsonify({"staff": user}), 201
    except staff_svc.StaffError as e:
        return error(str(e), 400)


@bp.post("/staff/<int:staff_id>/deactivate")
@owner_required
def staff_deactivate(staff_id):
    try:
        return jsonify({"staff": staff_svc.set_active(
            get_db(), staff_id, False,
            acting_staff_id=(current_staff() or {}).get("id"))})
    except staff_svc.StaffError as e:
        return error(str(e), 400)


@bp.post("/staff/<int:staff_id>/activate")
@owner_required
def staff_activate(staff_id):
    try:
        return jsonify({"staff": staff_svc.set_active(get_db(), staff_id, True)})
    except staff_svc.StaffError as e:
        return error(str(e), 400)


@bp.post("/staff/<int:staff_id>/reset-password")
@owner_required
def staff_reset_password(staff_id):
    try:
        return jsonify({"staff": staff_svc.reset_password(
            get_db(), staff_id, json_body(request).get("password"))})
    except staff_svc.StaffError as e:
        return error(str(e), 400)


@bp.post("/theme/preview")
@owner_required
def theme_preview():
    data = json_body(request)
    try:
        return jsonify(theme_svc.parse_theme_prompt(
            data.get("prompt"), conn=get_db(),
            settings=ai_providers.settings_from_config(current_app.config),
            spotlight_item_id=data.get("spotlight_item_id")))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/theme/activate")
@owner_required
def theme_activate():
    data = json_body(request)
    try:
        return jsonify(theme_svc.activate_theme(
            get_db(), data.get("prompt"), data.get("coupon_code"),
            created_by=(current_staff() or {}).get("username", "owner"),
            rules_override=data.get("coupon_rules") or data.get("rules"),
            spotlight_item_id=data.get("spotlight_item_id"),
            settings=ai_providers.settings_from_config(
                current_app.config))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/theme/deactivate")
@owner_required
def theme_deactivate():
    return jsonify(theme_svc.deactivate_theme(get_db()))


@bp.get("/theme")
@OPS
def theme_current():
    return jsonify({"theme": theme_svc.active_theme(get_db()),
                    "packs": sorted(theme_svc.PACKS)})


@bp.get("/dead-hours")
@OPS
def dead_hours_proposal():
    return jsonify(dead_hours.proposal(get_db()))


@bp.post("/dead-hours/approve")
@owner_required
def dead_hours_approve():
    data = json_body(request)
    try:
        return jsonify(dead_hours.approve(
            get_db(), data.get("coupon_code"),
            discount_percent=data.get("discount_percent", 20),
            category=data.get("category", "all coffees"),
            valid_days=data.get("valid_days", 7),
            max_recipients=data.get("max_recipients", 500),
            messaging_settings=messaging.settings_from_config(current_app.config),
            weekday_name=data.get("weekday_name"),
            time_label=data.get("time"),
            rules_override=data.get("coupon_rules") or data.get("rules"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/orders/<int:order_id>/refund")
@owner_required
def refund(order_id):
    settings = payment_svc.settings_from_config(current_app.config)
    client = payment_svc.client_from_settings(settings)
    try:
        return jsonify(payment_svc.refund_order(get_db(), order_id, client))
    except payment_svc.PaymentError as e:
        return error(str(e), 400)


# ------------------------------------------- Coupon Builder v2 + dishes
@bp.get("/menu-manager")
@OPS
def menu_manager():
    return jsonify(coupon_svc.menu_manager(get_db()))


@bp.post("/coupons/parse")
@owner_required
def coupons_parse():
    data = json_body(request)
    try:
        return jsonify(core.parse_offer_prompt(
            data.get("prompt"), conn=get_db(),
            settings=ai_providers.settings_from_config(current_app.config)))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/coupons")
@owner_required
def coupons_create():
    try:
        return jsonify(coupon_svc.create_manual_coupon(
            get_db(), json_body(request),
            created_by=(current_staff() or {}).get("username", "owner"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/highlights/parse")
@owner_required
def highlights_parse():
    try:
        return jsonify(coupon_svc.parse_highlight_prompt(
            json_body(request).get("prompt"), conn=get_db()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/highlights")
@owner_required
def highlights_create():
    data = json_body(request)
    try:
        if data.get("prompt") and not data.get("menu_item_id"):
            parsed = coupon_svc.parse_highlight_prompt(
                data["prompt"], conn=get_db())
            data = {**parsed, **{k: v for k, v in data.items()
                                 if v not in (None, "")}}
        return jsonify(coupon_svc.create_highlight(
            get_db(), data.get("menu_item_id"),
            badge_text=data.get("badge_text"),
            priority=data.get("priority", 0),
            starts_on=data.get("starts_on"), ends_on=data.get("ends_on"),
            source=data.get("source", "manual"),
            created_by=(current_staff() or {}).get("username", "owner"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/highlights/<int:highlight_id>/off")
@owner_required
def highlights_off(highlight_id):
    try:
        return jsonify(coupon_svc.turn_off_highlight(get_db(), highlight_id))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/dish-offers")
@owner_required
def dish_offers_create():
    data = json_body(request)
    try:
        return jsonify(coupon_svc.create_dish_offer(
            get_db(), data.get("menu_item_id"),
            offer_price_paise=data.get("offer_price_paise"),
            offer_price_rupees=data.get("offer_price_rupees"),
            starts_on=data.get("starts_on"), ends_on=data.get("ends_on"),
            created_by=(current_staff() or {}).get("username", "owner"))), 201
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/dish-offers/<int:offer_id>/off")
@owner_required
def dish_offers_off(offer_id):
    try:
        return jsonify(coupon_svc.turn_off_dish_offer(
            get_db(), offer_id,
            staff_username=(current_staff() or {}).get("username", "owner")))
    except ValueError as e:
        return error(str(e), 400)


# -------------------------------------- owner delete / pause liberty
def _staff():
    st = current_staff() or {}
    return st.get("username", "owner"), st.get("role", "owner")


@bp.post("/coupons/<int:offer_id>/delete")
@owner_required
def coupons_delete(offer_id):
    try:
        return jsonify(coupon_svc.delete_coupon(get_db(), offer_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/coupons/<int:offer_id>/pause")
@owner_required
def coupons_pause(offer_id):
    try:
        return jsonify(coupon_svc.pause_coupon(get_db(), offer_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/coupons/<int:offer_id>/resume")
@owner_required
def coupons_resume(offer_id):
    try:
        return jsonify(coupon_svc.resume_coupon(get_db(), offer_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/coupons/<int:offer_id>/edit")
@owner_required
def coupons_edit(offer_id):
    try:
        return jsonify(coupon_svc.edit_coupon(
            get_db(), offer_id, json_body(request), *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/design/<int:template_id>/delete")
@owner_required
def banner_design_delete(template_id):
    try:
        return jsonify(banner_designer.delete_banner(
            get_db(), template_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/banners/design/<int:template_id>/pause")
@owner_required
def banner_design_pause(template_id):
    try:
        return jsonify(banner_designer.pause_banner(
            get_db(), template_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.get("/themes")
@OPS
def themes_list():
    return jsonify({"themes": theme_svc.list_themes(get_db()),
                    "active": theme_svc.active_theme(get_db())})


@bp.post("/themes/<int:theme_id>/delete")
@owner_required
def themes_delete(theme_id):
    try:
        return jsonify(theme_svc.delete_theme(get_db(), theme_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/themes/<int:theme_id>/pause")
@owner_required
def themes_pause(theme_id):
    try:
        return jsonify(theme_svc.pause_theme(get_db(), theme_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.post("/themes/<int:theme_id>/resume")
@owner_required
def themes_resume(theme_id):
    try:
        return jsonify(theme_svc.resume_theme(get_db(), theme_id, *_staff()))
    except ValueError as e:
        return error(str(e), 400)


@bp.get("/audit")
@OPS
def owner_audit_list():
    return jsonify({"audit": coupon_svc.list_audit(get_db(), 50)})
