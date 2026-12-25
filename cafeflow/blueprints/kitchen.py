"""Kitchen display + counter APIs. Demo reuses owner session; staff roles
(kitchen/cashier) land in B4 — see FLASK_BACKEND.md."""
from flask import Blueprint, jsonify

import orders as svc
from ..auth import owner_required
from ..db import get_db
from ..errors import error

bp = Blueprint("kitchen", __name__)


@bp.get("/api/kitchen/orders")
@owner_required
def queue():
    return jsonify(svc.kitchen_queue(get_db()))


@bp.post("/api/kitchen/orders/<int:order_id>/<action>")
@owner_required
def transition(order_id, action):
    try:
        return jsonify(svc.transition_order(get_db(), order_id, action))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    except svc.OrderConflictError as e:
        return error(str(e), 409)
    except svc.OrderError as e:
        return error(str(e), 400)


@bp.post("/api/counter/orders/<int:order_id>/cash")
@owner_required
def mark_cash(order_id):
    try:
        return jsonify(svc.mark_cash_paid(get_db(), order_id, marked_by="owner-demo"))
    except svc.OrderNotFoundError as e:
        return error(str(e), 404)
    except svc.OrderConflictError as e:
        return error(str(e), 409)
