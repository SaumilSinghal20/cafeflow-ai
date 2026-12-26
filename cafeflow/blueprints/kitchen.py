"""Kitchen display + counter APIs (B4 role matrix).
Verified check-in lives here too: owner/manager/cashier only.

kitchen endpoints: owner/manager/kitchen. counter: owner/manager/cashier.
Cashier cannot open the KDS; kitchen cannot mark cash.
"""
from flask import Blueprint, jsonify

import core
import orders as svc
from ..auth import current_staff, role_required
from ..db import get_db
from flask import request

from ..errors import error, json_body

bp = Blueprint("kitchen", __name__)
KITCHEN = role_required("owner", "manager", "kitchen")
COUNTER = role_required("owner", "manager", "cashier")


@bp.get("/api/kitchen/orders")
@KITCHEN
def queue():
    return jsonify(svc.kitchen_queue(get_db()))


@bp.post("/api/kitchen/orders/<int:order_id>/<action>")
@KITCHEN
def transition(order_id, action):
    try:
        return jsonify(svc.transition_order(get_db(), order_id, action))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    except svc.OrderConflictError as e:
        return error(str(e), 409)
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.get("/api/kitchen/service-requests")
@KITCHEN
def service_requests():
    return jsonify(svc.list_service_requests(get_db()))


@bp.post("/api/kitchen/service-requests/<int:request_id>/resolve")
@KITCHEN
def resolve_service(request_id):
    try:
        return jsonify(svc.resolve_service_request(get_db(), request_id))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    except svc.OrderConflictError as e:
        return error(str(e), 409)


@bp.get("/api/counter/orders")
@COUNTER
def counter():
    return jsonify(svc.counter_orders(get_db()))


@bp.post("/api/counter/orders/<int:order_id>/cash")
@COUNTER
def mark_cash(order_id):
    staff = current_staff() or {}
    try:
        return jsonify(svc.mark_cash_paid(
            get_db(), order_id,
            marked_by=staff.get("username") or "counter"))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    except svc.OrderConflictError as e:
        return error(str(e), 409)


@bp.get("/api/counter/checkins")
@COUNTER
def checkins():
    """Today's paid bookings awaiting / done check-in (no PIN material)."""
    return jsonify(core.awaiting_checkins(get_db()))


@bp.post("/api/counter/check-in")
@COUNTER
def check_in():
    """Verify booking reference (or phone) + one-time PIN at arrival.
    Locks the paid token as bill credit; PIN cannot be reused."""
    data = json_body(request)
    staff = current_staff() or {}
    try:
        return jsonify(core.check_in_reservation(
            get_db(), reference=data.get("reference"),
            phone=data.get("phone"), pin=data.get("pin"),
            staff_username=staff.get("username") or "counter"))
    except core.CheckinError as e:
        return error(str(e), e.status)


@bp.post("/api/counter/late-guest/lookup")
@COUNTER
def late_guest_lookup():
    """Late guest lookup: verify PIN (paid) or ref+phone (unpaid), return
    booking details + tables actually free now. Consumes nothing."""
    data = json_body(request)
    try:
        return jsonify(core.lookup_late_guest(
            get_db(), reference=data.get("reference"),
            phone=data.get("phone"), pin=data.get("pin")))
    except core.CheckinError as e:
        return error(str(e), e.status)


@bp.post("/api/counter/late-guest/reallocate")
@COUNTER
def late_guest_reallocate():
    """Allot a late guest the same/another free table (token credit
    carries, deducted once) or waitlist them with credit preserved."""
    data = json_body(request)
    staff = current_staff() or {}
    try:
        return jsonify(core.reallocate_late_guest(
            get_db(), reference=data.get("reference"),
            phone=data.get("phone"), pin=data.get("pin"),
            table_code=data.get("table_code"),
            waitlist=bool(data.get("waitlist")),
            staff_username=staff.get("username") or "counter"))
    except core.CheckinError as e:
        return error(str(e), e.status)
