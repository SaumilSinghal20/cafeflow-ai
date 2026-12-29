"""Razorpay payments integration (Phase B4) — code-complete, env-gated.

Active ONLY when RAZORPAY_KEY_ID + RAZORPAY_KEY_SECRET are set (test-mode
keys Saumil provides via Render env; never CommunityLearn live keys, never
keys in code/repo). Without keys the labelled mock flow is unchanged.

Flow: order placed (payment_status=created) -> server creates Razorpay
order (amount paise, receipt=cafeflow order id) -> checkout.js on /order
-> verify HMAC signature server-side -> captured -> kitchen fires.
Webhook (payment.captured/failed/authorized, refund.*) is the source of
truth if the browser dies mid-payment; events are deduped by event id.
Payment states are distinct: created/authorized/captured/failed/refunded
(payments.status; orders.payment_status mirrors, with legacy 'paid' =
captured for mock/cash).
"""
import hashlib
import hmac
import json
import urllib.error
import urllib.request

import core

PAID_STATUSES = ("paid", "captured")  # kitchen fires / revenue counts


class PaymentError(ValueError):
    pass


def ensure_payment_schema(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(payments)")]
    for col, ddl in [("gateway_order_id", "TEXT"),
                     ("gateway_payment_id", "TEXT"),
                     ("provider", "TEXT DEFAULT 'mock'")]:
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE payments ADD COLUMN {col} {ddl}")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS webhook_events (
            id INTEGER PRIMARY KEY,
            provider TEXT NOT NULL DEFAULT 'razorpay',
            event_id TEXT NOT NULL UNIQUE,
            event_type TEXT NOT NULL,
            payload TEXT,
            processed_at TEXT NOT NULL
        )""")
    conn.commit()


def settings_from_config(config):
    get = config.get if hasattr(config, "get") else lambda k, d=None: d
    return {
        "key_id": get("RAZORPAY_KEY_ID", "") or "",
        "key_secret": get("RAZORPAY_KEY_SECRET", "") or "",
        "webhook_secret": get("RAZORPAY_WEBHOOK_SECRET", "") or "",
        "transport": get("RAZORPAY_TRANSPORT"),
    }


def is_enabled(settings):
    return bool(settings and settings.get("key_id")
                and settings.get("key_secret"))


class RazorpayClient:
    """Minimal Razorpay REST client (no SDK dependency). Transport is
    injectable so tests mock the API without network or real keys."""

    BASE = "https://api.razorpay.com/v1"

    def __init__(self, key_id, key_secret, transport=None):
        if not key_id or not key_secret:
            raise PaymentError("Razorpay keys are not configured.")
        self.key_id = key_id
        self.key_secret = key_secret
        self._transport = transport

    def _request(self, method, path, payload=None):
        if self._transport is not None:
            return self._transport(method, path, payload)
        import base64
        auth = base64.b64encode(
            f"{self.key_id}:{self.key_secret}".encode()).decode()
        req = urllib.request.Request(
            self.BASE + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": f"Basic {auth}",
                     "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            raise PaymentError(f"Razorpay API error ({e.code}): {body}")
        except Exception as e:
            raise PaymentError(f"Could not reach Razorpay: {e}")

    def create_order(self, amount_paise, receipt, notes=None):
        return self._request("POST", "/orders", {
            "amount": int(amount_paise), "currency": "INR",
            "receipt": str(receipt), "payment_capture": 1,
            "notes": notes or {}})

    def refund(self, gateway_payment_id, amount_paise=None):
        payload = {}
        if amount_paise:
            payload["amount"] = int(amount_paise)
        return self._request(
            "POST", f"/payments/{gateway_payment_id}/refund", payload)


def client_from_settings(settings):
    if not is_enabled(settings):
        return None
    return RazorpayClient(settings["key_id"], settings["key_secret"],
                          transport=settings.get("transport"))


# ------------------------------------------------------------- signatures
def verify_checkout_signature(razorpay_order_id, razorpay_payment_id,
                              signature, key_secret):
    """HMAC-SHA256 of '<order_id>|<payment_id>' with the key secret."""
    if not all([razorpay_order_id, razorpay_payment_id, signature, key_secret]):
        return False
    expected = hmac.new(
        key_secret.encode(),
        f"{razorpay_order_id}|{razorpay_payment_id}".encode(),
        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature))


def verify_webhook_signature(raw_body, signature, webhook_secret):
    """HMAC-SHA256 of the raw request body with the webhook secret."""
    if not signature or not webhook_secret:
        return False
    if isinstance(raw_body, str):
        raw_body = raw_body.encode()
    expected = hmac.new(webhook_secret.encode(), raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature))


# ------------------------------------------------------------ state changes
def _set_payment_state(conn, order_id, state, gateway_payment_id=None):
    """Mirror payment state onto payments + orders; captured fires kitchen
    (placed -> accepted). Idempotent: re-applying the same state is a no-op
    beyond timestamps."""
    now = core._now()
    order = conn.execute("SELECT * FROM orders WHERE id = ?",
                         (order_id,)).fetchone()
    if not order:
        raise PaymentError("Order not found.")
    if order["payment_status"] == "refunded" and state != "refunded":
        return dict(order)  # refunded is terminal for payment state
    conn.execute(
        """UPDATE payments SET status = ?, gateway_payment_id = COALESCE(?, gateway_payment_id),
           paid_at = CASE WHEN ? IN ('captured','paid') THEN ? ELSE paid_at END
           WHERE order_id = ?""",
        (state, gateway_payment_id, state, now, order_id))
    if state == "captured" and order["status"] == "placed":
        conn.execute(
            """UPDATE orders SET payment_status = 'captured', status = 'accepted',
               accepted_at = ? WHERE id = ?""", (now, order_id))
    else:
        conn.execute("UPDATE orders SET payment_status = ? WHERE id = ?",
                     (state, order_id))
    conn.commit()
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?",
                             (order_id,)).fetchone())


def attach_razorpay_order(conn, order_id, client):
    """Create the Razorpay order for a placed cafeflow order; returns the
    checkout payload for checkout.js (key_id is publishable, secret never
    leaves the server)."""
    order = conn.execute("SELECT * FROM orders WHERE id = ?",
                         (order_id,)).fetchone()
    if not order:
        raise PaymentError("Order not found.")
    rzp = client.create_order(
        order["total_paise"], receipt=f"cafeflow-{order_id}",
        notes={"cafeflow_order_id": str(order_id)})
    conn.execute(
        """UPDATE payments SET gateway_order_id = ?, provider = 'razorpay',
           method = 'razorpay', status = 'created' WHERE order_id = ?""",
        (rzp["id"], order_id))
    conn.execute(
        "UPDATE orders SET payment_status = 'created', payment_method = 'razorpay' "
        "WHERE id = ?", (order_id,))
    conn.commit()
    return {
        "provider": "razorpay", "key_id": client.key_id,
        "razorpay_order_id": rzp["id"], "amount_paise": order["total_paise"],
        "currency": "INR", "order_id": order_id,
        "name": "Brew & Bean, Agra",
        "description": f"Table order #{order_id}",
    }


def confirm_checkout(conn, order_id, razorpay_order_id, razorpay_payment_id,
                     signature, key_secret):
    payment = conn.execute(
        "SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
    if not payment or payment["gateway_order_id"] != razorpay_order_id:
        raise PaymentError("Payment does not match this order.")
    if razorpay_payment_id and conn.execute(
            """SELECT 1 FROM payments WHERE gateway_payment_id=?
               AND order_id<>?""",
            (razorpay_payment_id, order_id)).fetchone():
        raise PaymentError(
            "This payment has already been used for another order.")
    if not verify_checkout_signature(razorpay_order_id, razorpay_payment_id,
                                     signature, key_secret):
        _set_payment_state(conn, order_id, "failed", razorpay_payment_id)
        raise PaymentError("Payment signature verification failed.")
    return _set_payment_state(conn, order_id, "captured", razorpay_payment_id)


def handle_webhook(conn, payload, event_id):
    """Apply a verified webhook payload. Deduped by event_id: a duplicate
    delivery returns {'duplicate': True} and changes nothing."""
    event_type = payload.get("event", "")
    existing = conn.execute(
        "SELECT 1 FROM webhook_events WHERE event_id = ?", (event_id,)).fetchone()
    if existing:
        return {"duplicate": True, "event": event_type}
    conn.execute(
        """INSERT INTO webhook_events (provider, event_id, event_type, payload, processed_at)
           VALUES ('razorpay', ?, ?, ?, ?)""",
        (event_id, event_type, json.dumps(payload)[:4000], core._now()))
    conn.commit()

    entity = (((payload.get("payload") or {}).get("payment") or {})
              .get("entity") or {})
    refund_entity = (((payload.get("payload") or {}).get("refund") or {})
                     .get("entity") or {})
    gateway_order_id = entity.get("order_id")
    gateway_payment_id = entity.get("id") or refund_entity.get("payment_id")
    payment = None
    if gateway_order_id:
        payment = conn.execute(
            "SELECT * FROM payments WHERE gateway_order_id = ?",
            (gateway_order_id,)).fetchone()
    if not payment and gateway_payment_id:
        payment = conn.execute(
            "SELECT * FROM payments WHERE gateway_payment_id = ?",
            (gateway_payment_id,)).fetchone()
    if not payment:
        # Unified checkout (token + pre-order) shares this webhook.
        state0 = {"payment.captured": "captured",
                  "payment.authorized": "authorized",
                  "payment.failed": "failed",
                  "refund.created": "refunded",
                  "refund.processed": "refunded"}.get(event_type)
        if state0:
            import checkout as checkout_svc
            hit = checkout_svc.capture_from_webhook(
                conn, gateway_order_id, gateway_payment_id, state0,
                amount_paise=entity.get("amount"))
            if hit:
                return {"duplicate": False, "event": event_type,
                        "matched": True, **hit}
        return {"duplicate": False, "event": event_type, "matched": False}

    if (event_type == "payment.captured" and entity.get("amount") is not None):
        order_amt = conn.execute(
            "SELECT total_paise FROM orders WHERE id=?",
            (payment["order_id"],)).fetchone()
        if order_amt and int(entity["amount"]) != int(order_amt[0]):
            return {"duplicate": False, "event": event_type,
                    "matched": True, "order_id": payment["order_id"],
                    "state": "amount_mismatch"}
    state = {
        "payment.captured": "captured",
        "payment.authorized": "authorized",
        "payment.failed": "failed",
        "refund.created": "refunded",
        "refund.processed": "refunded",
    }.get(event_type)
    if state:
        # Authorized after captured must not downgrade the order.
        order = conn.execute("SELECT payment_status FROM orders WHERE id = ?",
                             (payment["order_id"],)).fetchone()
        if not (state in ("authorized", "failed")
                and order["payment_status"] in PAID_STATUSES):
            _set_payment_state(conn, payment["order_id"], state,
                               gateway_payment_id)
    return {"duplicate": False, "event": event_type, "matched": True,
            "order_id": payment["order_id"], "state": state}


def refund_order(conn, order_id, client=None):
    """Owner-only refund (enforced in blueprint). Real Razorpay refund when
    configured; labelled mock refund otherwise so demo flow is testable."""
    order = conn.execute("SELECT * FROM orders WHERE id = ?",
                         (order_id,)).fetchone()
    if not order:
        raise PaymentError("Order not found.")
    if order["payment_status"] not in PAID_STATUSES:
        raise PaymentError(
            f"Only paid orders can be refunded (status: {order['payment_status']}).")
    raise PaymentError(
        "Food payment is non-refundable (QR and pre-order). Only a "
        "table-only booking token can be refunded, on cancellation "
        "2+ hours before the slot.")
    payment = conn.execute(
        "SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
    result = {"order_id": order_id, "amount_paise": order["total_paise"]}
    if client is not None and payment and payment["gateway_payment_id"]:
        rzp = client.refund(payment["gateway_payment_id"],
                            order["total_paise"])
        result.update({"provider": "razorpay", "refund_id": rzp.get("id"),
                       "mock": False})
    else:
        result.update({"provider": "mock", "mock": True,
                       "note": "Mock refund — no real money moved. Configure "
                               "Razorpay keys for real refunds."})
    _set_payment_state(conn, order_id, "refunded",
                       payment["gateway_payment_id"] if payment else None)
    result["payment_status"] = "refunded"
    return result
