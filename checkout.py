"""Unified checkout: reservation token + optional pre-order food, ONE payment.

Seat-hold session: creating a checkout puts the specific table/slot on a
10-minute hold (reservations.status='hold', DB unique index on active
table+slot). Nobody else can book that table/slot during the hold; expiry
releases seat + cart + reserved welcome coupon. Resuming with the same
idempotency key returns the same hold WITHOUT extending it.

Money: amount_payable = token (future date / large party) + food total
(subtotal - one coupon + GST). Same-day free table + food = food only.
Token is later deducted from the in-cafe bill after PIN check-in
(orders.place_order); excess becomes cafe credit, never negative bill.

Payments: Razorpay when env keys set (server order + HMAC verify +
webhook), labelled mock otherwise. States: created/authorized/captured/
failed/refunded/partially_refunded/expired.
"""
import secrets
from datetime import date, datetime, timedelta

import core
import coupons
import orders as order_svc
import payments as payment_svc

REFUND_COPY = ("Food payment is non-refundable. Table token (table-only "
               "booking) is refunded on free cancellation up to 2 hours "
               "before your slot; later / no-show the token is kept.")


class CheckoutError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _payload(conn, cp):
    res = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (cp["reservation_id"],)).fetchone()
    food = None
    if cp["order_id"]:
        o = conn.execute("SELECT * FROM orders WHERE id=?",
                         (cp["order_id"],)).fetchone()
        if o:
            food = {"order_id": o["id"], "status": o["status"],
                    "subtotal_paise": o["subtotal_paise"],
                    "discount_paise": o["discount_paise"],
                    "gst_paise": o["gst_paise"],
                    "total_paise": o["total_paise"],
                    "coupon_code": o["coupon_code"],
                    "scheduled_for": o["scheduled_for"] if "scheduled_for" in o.keys() else None,
                    "items": order_svc._order_dict(conn, o)["items"]}
    return {
        "checkout_id": cp["id"], "purpose": cp["purpose"],
        "status": cp["status"], "payment_status": cp["status"],
        "provider": cp["provider"],
        "mock_payment": cp["provider"] == "mock",
        "reservation_id": cp["reservation_id"],
        "confirmation_code": res["confirmation_code"] if res else None,
        "reservation_status": res["status"] if res else None,
        "date": res["date"] if res else None,
        "time": res["time"] if res else None,
        "party_size": res["party_size"] if res else None,
        "table_code": res["table_code"] if res else None,
        "hold_expires_at": res["hold_expires_at"] if res else None,
        "token_amount_paise": cp["token_amount_paise"],
        "token_status": res["token_status"] if res else None,
        "food": food,
        "food_amount_paise": cp["food_amount_paise"],
        "amount_payable_paise": cp["amount_paise"],
        "amount_paise": cp["amount_paise"],
        "refund_amount_paise": cp["refund_amount_paise"],
        "coupon_code": cp["coupon_code"],
        "coupon_terms": (coupons.rules_from_offer(
            conn.execute("SELECT * FROM offers WHERE coupon_code=?",
                         (cp["coupon_code"],)).fetchone())["terms"]
            if cp["coupon_code"] and not cp["coupon_code"].startswith("WELCOME-")
            and conn.execute("SELECT 1 FROM offers WHERE coupon_code=?",
                             (cp["coupon_code"],)).fetchone() else ""),
        "payment_required": cp["status"] in ("created", "authorized"),
        "refund_copy": REFUND_COPY,
    }


def preview_food_coupon(conn, phone, customer_id, items, coupon_code=None,
                        gst_rate=order_svc.GST_RATE_DEFAULT, coupon_codes=None):
    """Price a reservation pre-order cart without taking a seat hold.

    Uses orders.price_cart, the same function create_checkout uses, so
    preview discount/GST/total match the checkout amount exactly.
    """
    if not items:
        raise CheckoutError("Add food to use a coupon, or remove the coupon.")
    try:
        priced = order_svc.price_cart(
            conn, items, coupon_code, phone, customer_id, gst_rate, coupon_codes)
    except order_svc.OrderError as e:
        raise CheckoutError(str(e))
    return order_svc.public_price_preview(priced)


def create_checkout(conn, name, phone, res_date, res_time, party_size,
                    table_code=None, items=None, coupon_code=None,
                    coupon_codes=None, idempotency_key=None, source_ip=None,
                    free_party_cap=6, walkin_buffer_fraction=0.20,
                    gst_rate=order_svc.GST_RATE_DEFAULT,
                    razorpay_enabled=False):
    if not idempotency_key or len(str(idempotency_key)) < 8:
        raise CheckoutError("idempotency_key is required.")
    core.expire_stale_holds(conn)
    existing = conn.execute(
        "SELECT * FROM checkout_payments WHERE idempotency_key=?",
        (idempotency_key,)).fetchone()
    if existing:
        if existing["phone"] != phone:
            raise CheckoutError("Checkout session belongs to another customer.", 409)
        if existing["status"] == "expired":
            raise CheckoutError(
                "Your 10-minute hold expired and the table was released. "
                "Please book again.", 409)
        d = _payload(conn, existing)
        d["idempotent_replay"] = True
        return d, False

    items = items or []
    if items and not (table_code or "").strip():
        raise CheckoutError(
            "Pick a table on the floor plan to pre-order food.")
    code = order_svc.normalize_coupon_codes(coupon_code, coupon_codes)
    if code and not items:
        raise CheckoutError("Add food to use a coupon, or remove the coupon.")
    customer = conn.execute("SELECT * FROM customers WHERE phone=?",
                            (phone,)).fetchone()
    customer_id = customer["id"] if customer else core.upsert_customer(conn, name, phone)
    # Validate + price food/coupon BEFORE taking the seat hold, using the
    # exact shared pricing function behind the live coupon preview.
    line_items = []
    subtotal = discount = gst = food_total = 0
    offer = welcome = None
    allocations = []
    coupon_terms = ""
    if items:
        try:
            priced = order_svc.price_cart(
                conn, items, code, phone, customer_id, gst_rate)
        except order_svc.OrderError as e:
            raise CheckoutError(str(e))
        line_items = priced["_line_items"]
        subtotal = priced["subtotal_paise"]
        discount, offer, welcome = (priced["discount_paise"], priced["_offer"],
                                    priced["_welcome"])
        allocations, coupon_terms = priced["_allocations"], priced["coupon_terms"]
        gst, food_total = priced["gst_paise"], priced["total_paise"]

    try:
        d = date.fromisoformat(str(res_date))
    except (TypeError, ValueError):
        raise CheckoutError("Date must be YYYY-MM-DD.")
    party_size = int(party_size or 2)
    # Table+food: NO table charge — food payment itself confirms the seat.
    # Token only for table-only booking (future date / large party).
    token = 0
    if not line_items and (d > core.today()
                           or party_size > (free_party_cap or 6)):
        token = core.token_amount_for(conn, party_size)
    if not line_items and token == 0:
        raise CheckoutError(
            "Nothing to pay: same-day table booking is free. "
            "Use the normal reservation flow.")
    # Vacant-seat check + 10-minute seat lock (hold row + unique index).
    # Only allow food pre-order when the table is free for the slot;
    # create_reservation enforces table/slot/capacity atomically enough
    # via the partial unique index (race loser gets SlotFullError).
    try:
        r = core.create_reservation(
            conn, name, phone, res_date, res_time, party_size,
            source_ip=source_ip, hold_minutes=core.HOLD_MINUTES,
            free_party_cap=free_party_cap,
            walkin_buffer_fraction=walkin_buffer_fraction,
            table_code=table_code, token_amount_paise=token, notify=False,
            token_checkout=True)
    except core.SlotFullError as e:
        raise CheckoutError(str(e), 409)
    except core.ReservationLimitError as e:
        raise CheckoutError(str(e), 409)
    except core.DepositRequiredError as e:
        raise CheckoutError(str(e), 402)

    order_id = None
    now = core._now()
    try:
        if line_items:
            table = conn.execute("SELECT * FROM cafe_tables WHERE label=?",
                                 (table_code.strip().upper(),)).fetchone()
            if not table:
                raise CheckoutError("Pick a table on the floor plan to pre-order food.")
            session = conn.execute(
                """SELECT * FROM table_sessions WHERE table_id=? AND phone=?
                   AND status='open' ORDER BY id DESC LIMIT 1""",
                (table["id"], phone)).fetchone()
            if not session:
                cur = conn.execute(
                    """INSERT INTO table_sessions(table_id,customer_id,name,phone,
                       consent_marketing,opened_at) VALUES(?,?,?,?,0,?)""",
                    (table["id"], customer_id, name, phone, now))
                session_id = cur.lastrowid
            else:
                session_id = session["id"]
            cur = conn.execute(
                """INSERT INTO orders(session_id,customer_id,table_id,status,
                   payment_status,payment_method,subtotal_paise,discount_paise,
                   gst_paise,total_paise,coupon_code,idempotency_key,
                   estimated_minutes,placed_at,kind,scheduled_for,reservation_id)
                   VALUES(?,?,?,'scheduled','created','checkout',?,?,?,?,?,?,5,?,
                          'preorder',?,?)""",
                (session_id, customer_id, table["id"], subtotal, discount, gst,
                 food_total, code, f"{idempotency_key}:order", now,
                 f"{res_date}T{res_time}:00", r["id"]))
            order_id = cur.lastrowid
            for (item, qty, notes), alloc in zip(line_items, allocations):
                conn.execute(
                    """INSERT INTO order_items(order_id,menu_item_id,
                       name_snapshot,price_paise_snapshot,
                       list_price_paise_snapshot,discount_paise,qty,notes)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (order_id, item["id"], item["name"], item["price_paise"],
                     item.get("original_price_paise", item["price_paise"]),
                     alloc, qty, notes))
            conn.execute(
                """INSERT INTO payments(order_id,method,amount_paise,status,
                   created_at) VALUES(?,'checkout',?,'created',?)""",
                (order_id, food_total, now))
        purpose = "reservation_token" if token else "preorder_food"
        cur = conn.execute(
            """INSERT INTO checkout_payments(purpose,reservation_id,order_id,
               phone,token_amount_paise,food_amount_paise,amount_paise,status,
               provider,coupon_code,idempotency_key,created_at)
               VALUES(?,?,?,?,?,?,?,'created',?,?,?,?)""",
            (purpose, r["id"], order_id, phone, token, food_total,
             token + food_total,
             "razorpay" if razorpay_enabled else "mock",
             code, idempotency_key, now))
        checkout_id = cur.lastrowid
        if welcome:
            cur_w = conn.execute(
                "UPDATE welcome_coupons SET status='reserved', checkout_id=? "
                "WHERE id=? AND status='issued'", (checkout_id, welcome["id"]))
            if cur_w.rowcount != 1:
                raise CheckoutError("Welcome coupon already used — it works only once.", 409)
        conn.commit()
    except Exception:
        conn.rollback()
        # Release the seat hold we just took if checkout assembly failed.
        conn.execute("UPDATE reservations SET status='expired' WHERE id=? "
                     "AND status='hold'", (r["id"],))
        conn.commit()
        raise
    cp = conn.execute("SELECT * FROM checkout_payments WHERE id=?",
                      (checkout_id,)).fetchone()
    return _payload(conn, cp), True


def _capture(conn, cp, gateway_payment_id, provider):
    """Idempotent capture: confirm reservation, PIN, coupon redemption."""
    if cp["status"] == "captured":
        return _payload(conn, cp)
    now = core._now()
    conn.execute(
        """UPDATE checkout_payments SET status='captured', provider=?,
           gateway_payment_id=COALESCE(?,gateway_payment_id), paid_at=?
           WHERE id=?""", (provider, gateway_payment_id, now, cp["id"]))
    conn.commit()
    res = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (cp["reservation_id"],)).fetchone()
    pin_payload = {}
    if res["token_status"] == "pending":
        pin_payload = core.pay_reservation_token(
            conn, cp["reservation_id"], gateway_payment_id or f"checkout-{cp['id']}")
    elif res["status"] == "hold":
        conn.execute("UPDATE reservations SET status='confirmed' WHERE id=?",
                     (cp["reservation_id"],))
        conn.commit()
        if cp["order_id"] and not res["checkin_pin_hash"]:
            # Paid pre-order: issue check-in PIN; staff check-in auto-fires it.
            pin = core._issue_checkin_pin(conn, cp["reservation_id"])
            conn.commit()
            res = conn.execute("SELECT * FROM reservations WHERE id=?",
                               (cp["reservation_id"],)).fetchone()
            pin_payload = core._checkin_payload(res, pin)
    if cp["order_id"]:
        conn.execute(
            "UPDATE orders SET payment_status='captured' WHERE id=?",
            (cp["order_id"],))
        conn.execute(
            """UPDATE payments SET status='captured', paid_at=?,
               gateway_txn_id=COALESCE(?,gateway_txn_id)
               WHERE order_id=?""", (now, gateway_payment_id, cp["order_id"]))
        # Record coupon redemption once, at capture (not on abandoned hold).
        code = cp["coupon_code"]
        if code and code.startswith("WELCOME-"):
            conn.execute(
                """UPDATE welcome_coupons SET status='used', used_at=?,
                   order_id=? WHERE code=? AND status='reserved'""",
                (now, cp["order_id"], code))
        elif code:
            offer = conn.execute("SELECT * FROM offers WHERE coupon_code=?",
                                 (code,)).fetchone()
            cust = conn.execute("SELECT id FROM customers WHERE phone=?",
                                (cp["phone"],)).fetchone()
            if offer and cust and not conn.execute(
                    "SELECT 1 FROM redemptions WHERE offer_id=? AND phone=? "
                    "AND redeemed_at>=?", (offer["id"], cp["phone"],
                                           cp["created_at"])).fetchone():
                conn.execute(
                    "INSERT INTO redemptions(offer_id,customer_id,phone,"
                    "redeemed_at) VALUES(?,?,?,?)",
                    (offer["id"], cust["id"], cp["phone"], now))
        conn.commit()
    cp = conn.execute("SELECT * FROM checkout_payments WHERE id=?",
                      (cp["id"],)).fetchone()
    d = _payload(conn, cp)
    d.update({k: v for k, v in pin_payload.items()
              if k in ("checkin_pin", "checkin_code", "checkin_instructions",
                       "checkin_status", "booking_reference")})
    d["message"] = ("Payment successful (demo mock — no real money). "
                    "Table confirmed; pre-order fires at your slot."
                    if provider == "mock" else
                    "Payment successful. Table confirmed; pre-order fires "
                    "at your slot.")
    return d


def pay_checkout(conn, checkout_id, phone, action=None, method=None,
                 razorpay_order_id=None, razorpay_payment_id=None,
                 razorpay_signature=None, settings=None, allow_mock=True):
    core.expire_stale_holds(conn)
    cp = conn.execute("SELECT * FROM checkout_payments WHERE id=?",
                      (checkout_id,)).fetchone()
    if not cp or cp["phone"] != phone:
        raise CheckoutError("Checkout not found.", 404)
    if cp["status"] == "captured":
        return _capture(conn, cp, cp["gateway_payment_id"], cp["provider"])
    if cp["status"] not in ("created", "authorized", "failed"):
        raise CheckoutError(
            "This checkout has expired and the table was released. "
            "Please book again.", 409)
    if cp["status"] == "failed":
        # Failed attempt, customer may retry while the seat hold lives.
        res = conn.execute("SELECT status FROM reservations WHERE id=?",
                           (cp["reservation_id"],)).fetchone()
        if not res or res["status"] == "expired":
            raise CheckoutError(
                "This checkout has expired and the table was released. "
                "Please book again.", 409)
    settings = settings or {}
    enabled = payment_svc.is_enabled(settings)
    if action == "create_order":
        if not enabled:
            if not allow_mock:
                raise CheckoutError(
                    "Online payment is not configured. Please call the cafe.",
                    503)
            return {"mock": True, "amount_paise": cp["amount_paise"],
                    "checkout_id": cp["id"]}
        client = payment_svc.client_from_settings(settings)
        rzp = client.create_order(
            cp["amount_paise"], receipt=f"checkout-{cp['id']}",
            notes={"cafeflow_checkout_id": str(cp["id"])})
        conn.execute(
            """UPDATE checkout_payments SET gateway_order_id=?,
               provider='razorpay', method='razorpay', status='created'
               WHERE id=?""",
            (rzp["id"], cp["id"]))
        conn.commit()
        return {"mock": False, "key_id": settings["key_id"],
                "razorpay_order_id": rzp["id"],
                "amount_paise": cp["amount_paise"], "checkout_id": cp["id"],
                "currency": "INR", "name": "Brew & Bean, Agra",
                "description": "Table booking / pre-order food"}
    if enabled:
        if cp["gateway_order_id"] != razorpay_order_id or not \
                payment_svc.verify_checkout_signature(
                    razorpay_order_id, razorpay_payment_id,
                    razorpay_signature, settings["key_secret"]):
            conn.execute("UPDATE checkout_payments SET status='failed' "
                         "WHERE id=?", (cp["id"],))
            conn.commit()
            raise CheckoutError("Payment verification failed.", 400)
        return _capture(conn, cp, razorpay_payment_id, "razorpay")
    if method != "mock" or not allow_mock:
        raise CheckoutError(
            "Demo mock payment is disabled. Please pay online.", 400)
    return _capture(conn, cp, f"mock_checkout_{secrets.token_hex(6)}", "mock")


def capture_from_webhook(conn, gateway_order_id, gateway_payment_id, state,
                         amount_paise=None):
    cp = None
    if gateway_order_id:
        cp = conn.execute(
            "SELECT * FROM checkout_payments WHERE gateway_order_id=?",
            (gateway_order_id,)).fetchone()
    if not cp and gateway_payment_id:
        cp = conn.execute(
            "SELECT * FROM checkout_payments WHERE gateway_payment_id=?",
            (gateway_payment_id,)).fetchone()
    if not cp:
        return None
    if (state == "captured" and amount_paise is not None
            and int(amount_paise) != int(cp["amount_paise"])):
        return {"checkout_id": cp["id"], "state": "amount_mismatch",
                "note": "Webhook amount does not match checkout amount; "
                        "not captured."}
    if state == "captured" and cp["status"] in ("created", "authorized", "failed"):
        core.expire_stale_holds(conn)
        cp = conn.execute("SELECT * FROM checkout_payments WHERE id=?",
                          (cp["id"],)).fetchone()
        if cp["status"] == "expired":
            return {"checkout_id": cp["id"], "state": "expired",
                    "note": "Late capture after hold expiry — refund required."}
        _capture(conn, cp, gateway_payment_id, "razorpay")
    elif state in ("authorized", "failed") and cp["status"] in ("created", "failed"):
        conn.execute("UPDATE checkout_payments SET status=? WHERE id=?",
                     (state, cp["id"]))
        conn.commit()
    elif state == "refunded":
        conn.execute(
            "UPDATE checkout_payments SET status='refunded', "
            "refund_amount_paise=amount_paise WHERE id=?", (cp["id"],))
        conn.commit()
    return {"checkout_id": cp["id"], "state": state}


def cancel_with_preorder(conn, reservation_id, razorpay_client=None):
    """Cancel reservation + linked pre-order per policy. Returns dict."""
    res = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (reservation_id,)).fetchone()
    slot = datetime.fromisoformat(f"{res['date']}T{res['time']}:00")
    early = core.cafe_now().replace(tzinfo=None) <= slot - timedelta(hours=2)
    token_status, token_refund = core.cancel_reservation_policy(conn, res)
    cp = conn.execute(
        """SELECT * FROM checkout_payments WHERE reservation_id=?
           AND status='captured' ORDER BY id DESC LIMIT 1""",
        (reservation_id,)).fetchone()
    order = None
    if cp and cp["order_id"]:
        order = conn.execute("SELECT * FROM orders WHERE id=?",
                             (cp["order_id"],)).fetchone()
    food_refund = 0
    prep_started = bool(order and order["status"] in
                        ("accepted", "preparing", "ready", "served"))
    if order and cp:
        food_refund = 0  # food payment is non-refundable, always
        if order["status"] in ("scheduled", "placed", "accepted"):
            conn.execute(
                "UPDATE orders SET status='cancelled', cancelled_at=? WHERE id=?",
                (core._now(), order["id"]))
    refund = (cp["token_amount_paise"] if (cp and token_refund) else 0) + food_refund
    # Token-only legacy payment (no checkout row): refund flag only.
    if not cp and token_refund:
        refund = res["token_amount_paise"]
    mock_refund = True
    if cp and refund > 0:
        if razorpay_client is not None and cp["gateway_payment_id"] \
                and cp["provider"] == "razorpay":
            razorpay_client.refund(cp["gateway_payment_id"], refund)
            mock_refund = False
        conn.execute(
            """UPDATE checkout_payments SET refund_amount_paise=?,
               status=? WHERE id=?""",
            (refund, "refunded" if refund >= cp["amount_paise"]
             else "partially_refunded", cp["id"]))
        if order and food_refund:
            conn.execute("UPDATE orders SET payment_status='refunded' WHERE id=?",
                         (order["id"],))
            conn.execute("UPDATE payments SET status='refunded' WHERE order_id=?",
                         (order["id"],))
    conn.execute("UPDATE reservations SET status='cancelled', token_status=? "
                 "WHERE id=?", (token_status, reservation_id))
    conn.commit()
    return {"id": reservation_id, "status": "cancelled",
            "token_status": token_status,
            "token_amount_paise": res["token_amount_paise"],
            "refund_due": refund > 0, "refund_amount_paise": refund,
            "food_refund_paise": food_refund,
            "early_cancellation": early, "prep_started": prep_started,
            "mock_refund": mock_refund if refund else None,
            "refund_copy": REFUND_COPY}


def admin_payments(conn):
    core.expire_stale_holds(conn)
    rows = conn.execute(
        "SELECT * FROM checkout_payments ORDER BY id DESC LIMIT 50").fetchall()
    order_rows = conn.execute(
        """SELECT p.id,p.order_id,p.method,p.amount_paise,p.status,
                  p.created_at,p.paid_at,o.kind,o.coupon_code,
                  o.booking_token_adjustment_paise,o.token_excess_paise
           FROM payments p JOIN orders o ON o.id=p.order_id
           ORDER BY p.id DESC LIMIT 50""").fetchall()
    tok = conn.execute(
        """SELECT
           COALESCE(SUM(CASE WHEN token_status='paid' THEN token_amount_paise END),0) paid,
           COALESCE(SUM(CASE WHEN token_status='refunded' THEN token_amount_paise END),0) refunded,
           COALESCE(SUM(CASE WHEN token_status='kept' THEN token_amount_paise END),0) kept,
           COALESCE(SUM(CASE WHEN token_status='credit' THEN token_amount_paise END),0) credit,
           COUNT(*) n FROM reservations WHERE token_amount_paise>0""").fetchone()
    adjusted = conn.execute(
        """SELECT COALESCE(SUM(booking_token_adjustment_paise),0) adj,
                  COALESCE(SUM(token_excess_paise),0) excess
           FROM orders""").fetchone()
    wel = conn.execute(
        """SELECT COUNT(*) issued,
           COALESCE(SUM(status='used'),0) used FROM welcome_coupons""").fetchone()
    return {
        "payments": [dict(r) for r in rows],
        "order_payments": [dict(r) for r in order_rows],
        "token_report": {
            "token_paid_paise": tok["paid"], "token_refunded_paise": tok["refunded"],
            "token_kept_paise": tok["kept"], "token_credit_paise": tok["credit"],
            "token_adjusted_in_bills_paise": adjusted["adj"],
            "token_excess_credit_paise": adjusted["excess"],
            "token_reservations": tok["n"]},
        "welcome": {"issued": wel["issued"], "used": wel["used"],
                    **core.welcome_settings(conn)},
        "token_refunds": [dict(r) for r in conn.execute(
            "SELECT * FROM token_refunds ORDER BY id DESC LIMIT 50").fetchall()],
        "note": "Mock payments move no real money; Razorpay captured only "
                "when test/live keys are configured in env.",
    }


def refund_token_discretionary(conn, reservation_id, staff_username,
                               staff_role, reason, razorpay_client=None):
    """Owner/manager discretionary token refund, anytime (even late/
    no-show kept tokens). Reason required; audit-logged. Food is never
    refunded here — token amount only."""
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise CheckoutError("A reason note is required for a token refund.")
    res = conn.execute("SELECT * FROM reservations WHERE id=?",
                       (reservation_id,)).fetchone()
    if not res:
        raise CheckoutError("Reservation not found.", 404)
    if not res["token_amount_paise"]:
        raise CheckoutError("No token was paid for this booking.")
    if res["token_status"] == "refunded":
        raise CheckoutError("Token already refunded.", 409)
    if res["token_status"] not in ("paid", "kept", "credit"):
        raise CheckoutError(
            f"Token is '{res['token_status']}' — nothing to refund.", 409)
    amount = int(res["token_amount_paise"])
    cp = conn.execute(
        """SELECT * FROM checkout_payments WHERE reservation_id=?
           AND status IN ('captured','partially_refunded')
           ORDER BY id DESC LIMIT 1""", (reservation_id,)).fetchone()
    provider, mock = "mock", True
    if cp and cp["provider"] == "razorpay" and cp["gateway_payment_id"] \
            and razorpay_client is not None:
        razorpay_client.refund(cp["gateway_payment_id"], amount)
        provider, mock = "razorpay", False
    now = core._now()
    cur = conn.execute(
        """INSERT INTO token_refunds(reservation_id,amount_paise,reason,
           staff_username,staff_role,provider,mock,created_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (reservation_id, amount, reason[:500], staff_username, staff_role,
         provider, 1 if mock else 0, now))
    conn.execute("UPDATE reservations SET token_status='refunded' WHERE id=?",
                 (reservation_id,))
    if cp:
        new_refund = int(cp["refund_amount_paise"] or 0) + amount
        conn.execute(
            """UPDATE checkout_payments SET refund_amount_paise=?, status=?
               WHERE id=?""",
            (new_refund,
             "refunded" if new_refund >= cp["amount_paise"]
             else "partially_refunded", cp["id"]))
    conn.commit()
    return {"id": reservation_id, "token_status": "refunded",
            "refund_amount_paise": amount, "reason": reason,
            "staff_username": staff_username, "staff_role": staff_role,
            "provider": provider, "mock_refund": mock,
            "audit_id": cur.lastrowid, "created_at": now,
            "note": "Token only — food payment remains non-refundable."}
