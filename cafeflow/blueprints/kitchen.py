"""Kitchen display + counter APIs (B4 role matrix).

kitchen endpoints: owner/manager/kitchen. counter: owner/manager/cashier.
Cashier cannot open the KDS; kitchen cannot mark cash.
"""
from flask import Blueprint, jsonify

import orders as svc
from ..auth import current_staff, role_required
from ..db import get_db
from ..errors import error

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
