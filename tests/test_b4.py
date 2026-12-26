"""Phase B4 tests: staff roles, Razorpay (mocked API), theme packs,
Dead-Hours Filler, WhatsApp provider abstraction."""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import unittest
import uuid
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import dead_hours
import messaging
import payments
import seed as seed_mod
import themes
from cafeflow import create_app

DEMO_LOGINS = {
    "owner": ("owner", "cafeflow-demo"),
    "manager": ("manager", "manager-demo"),
    "kitchen": ("kitchen", "kitchen-demo"),
    "cashier": ("cashier", "cashier-demo"),
}


class B4Base(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        conn = seed_mod.seed(self.db_path, customers=300, force=True)
        conn.close()
        self.app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                               "SECRET_KEY": "test-secret",
                               "RATE_RES_IP_PER_HOUR": 1000,
                               "RATE_RES_PHONE_PER_HOUR": 1000,
                               "RATE_AUTH_IP_PER_HOUR": 1000,
                               "RATE_AUTH_PHONE_PER_HOUR": 1000,
                               "RATE_AUTH_VERIFY_PER_HOUR": 1000})
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def staff_login(self, role, client=None):
        client = client or self.client
        username, password = DEMO_LOGINS[role]
        r = client.post("/api/staff/login",
                        json={"username": username, "password": password})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["staff"]["role"], role)
        return r

    def fresh_client(self, role=None):
        c = self.app.test_client()
        if role:
            self.staff_login(role, c)
        return c

    def open_session_and_order(self, method="online_mock"):
        owner = self.fresh_client("owner")
        tables = owner.get("/api/owner/tables").json["tables"]
        token = next(t["qr_token"] for t in tables if t["label"] == "W2")
        s = self.client.post("/api/order/session", json={
            "table_label": "W2", "token": token,
            "name": "Test Guest", "phone": "9811111111"})
        self.assertEqual(s.status_code, 201, s.json)
        items = self.client.get("/api/order/menu").json["items"]
        latte = next(i for i in items if i["name"] == "Taj Spanish Iced Latte")
        r = self.client.post("/api/order/orders", json={
            "session_id": s.json["session_id"],
            "items": [{"menu_item_id": latte["id"], "qty": 1}],
            "payment_method": method,
            "idempotency_key": str(uuid.uuid4())})
        return s.json, r


class TestStaffRoles(B4Base):
    # (method, path, allowed roles)
    MATRIX = [
        ("GET", "/api/owner/metrics", {"owner", "manager"}),
        ("GET", "/api/owner/reservations", {"owner", "manager"}),
        ("GET", "/api/owner/orders", {"owner", "manager"}),
        ("GET", "/api/owner/tables", {"owner", "manager"}),
        ("GET", "/api/owner/dead-hours", {"owner", "manager"}),
        ("GET", "/api/owner/inactive", {"owner"}),
        ("GET", "/api/owner/messages", {"owner"}),
        ("POST", "/api/owner/campaigns", {"owner"}),
        ("POST", "/api/owner/banners/publish", {"owner"}),
        ("POST", "/api/owner/theme/activate", {"owner"}),
        ("POST", "/api/owner/dead-hours/approve", {"owner"}),
        ("GET", "/api/owner/staff", {"owner"}),
        ("POST", "/api/owner/orders/1/refund", {"owner"}),
        ("GET", "/api/kitchen/orders", {"owner", "manager", "kitchen"}),
        ("GET", "/api/kitchen/service-requests", {"owner", "manager", "kitchen"}),
        ("GET", "/api/counter/orders", {"owner", "manager", "cashier"}),
    ]

    def test_role_matrix(self):
        for role in DEMO_LOGINS:
            client = self.fresh_client(role)
            for method, path, allowed in self.MATRIX:
                r = client.open(path, method=method, json={})
                if role in allowed:
                    self.assertNotIn(r.status_code, (401, 403),
                                     f"{role} {method} {path} -> {r.status_code}")
                else:
                    self.assertEqual(r.status_code, 403,
                                     f"{role} {method} {path} -> {r.status_code}")

    def test_unauth_and_customer_denied_everywhere_staff(self):
        paths = [(m, p) for m, p, _ in self.MATRIX]
        for method, path in paths:
            r = self.client.open(path, method=method, json={})
            self.assertEqual(r.status_code, 401, f"{method} {path}")
        # Customer session does not unlock staff.
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": "9812341251"})
        self.client.post("/api/auth/customer/verify", json={
            "phone": "9812341251", "code": r.json["demo_code"], "name": "Guest"})
        for method, path in paths:
            r = self.client.open(path, method=method, json={})
            self.assertEqual(r.status_code, 401, f"customer {method} {path}")

    def test_staff_crud_deactivate_reset(self):
        owner = self.fresh_client("owner")
        r = owner.post("/api/owner/staff", json={
            "username": "ravi.kitchen", "password": "ravi-secret-1",
            "role": "kitchen"})
        self.assertEqual(r.status_code, 201, r.json)
        staff_id = r.json["staff"]["id"]
        c = self.app.test_client()
        self.assertEqual(c.post("/api/staff/login", json={
            "username": "ravi.kitchen", "password": "ravi-secret-1"}).status_code, 200)
        # Deactivate -> login blocked.
        owner.post(f"/api/owner/staff/{staff_id}/deactivate")
        c2 = self.app.test_client()
        self.assertEqual(c2.post("/api/staff/login", json={
            "username": "ravi.kitchen", "password": "ravi-secret-1"}).status_code, 401)
        # Reactivate + reset password.
        owner.post(f"/api/owner/staff/{staff_id}/activate")
        owner.post(f"/api/owner/staff/{staff_id}/reset-password",
                   json={"password": "new-secret-22"})
        c3 = self.app.test_client()
        self.assertEqual(c3.post("/api/staff/login", json={
            "username": "ravi.kitchen", "password": "new-secret-22"}).status_code, 200)
        # Passwords hashed at rest.
        conn = core.connect(self.db_path)
        row = conn.execute("SELECT password_hash FROM staff_users WHERE id = ?",
                           (staff_id,)).fetchone()
        self.assertNotIn("new-secret-22", row["password_hash"])
        conn.close()

    def test_me_and_logout(self):
        self.staff_login("kitchen")
        me = self.client.get("/api/staff/me").json["staff"]
        self.assertEqual(me["role"], "kitchen")
        self.client.post("/api/staff/logout")
        self.assertEqual(self.client.get("/api/staff/me").status_code, 401)
        self.assertEqual(self.client.get("/api/kitchen/orders").status_code, 401)


class TestRazorpay(B4Base):
    SECRET = "test_key_secret"
    WEBHOOK_SECRET = "test_webhook_secret"

    def make_razorpay_app(self):
        calls = []

        def transport(method, path, payload):
            calls.append((method, path, payload))
            if path == "/orders":
                return {"id": "order_test123", "amount": payload["amount"],
                        "currency": "INR", "status": "created"}
            if path.endswith("/refund"):
                return {"id": "rfnd_test123", "status": "processed"}
            raise AssertionError(path)

        app = create_app({
            "DB_PATH": self.db_path, "TESTING": True,
            "SECRET_KEY": "test-secret",
            "RAZORPAY_KEY_ID": "rzp_test_demo",
            "RAZORPAY_KEY_SECRET": self.SECRET,
            "RAZORPAY_WEBHOOK_SECRET": self.WEBHOOK_SECRET,
            "RAZORPAY_TRANSPORT": transport,
            "RATE_AUTH_IP_PER_HOUR": 1000, "RATE_AUTH_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_VERIFY_PER_HOUR": 1000})
        self.app = app
        self.client = app.test_client()
        return calls

    def signature(self, order_id, payment_id):
        return hmac.new(self.SECRET.encode(),
                        f"{order_id}|{payment_id}".encode(),
                        hashlib.sha256).hexdigest()

    def test_signature_units(self):
        sig = self.signature("order_1", "pay_1")
        self.assertTrue(payments.verify_checkout_signature(
            "order_1", "pay_1", sig, self.SECRET))
        self.assertFalse(payments.verify_checkout_signature(
            "order_1", "pay_1", "deadbeef", self.SECRET))
        body = b'{"event":"payment.captured"}'
        wsig = hmac.new(self.WEBHOOK_SECRET.encode(), body,
                        hashlib.sha256).hexdigest()
        self.assertTrue(payments.verify_webhook_signature(
            body, wsig, self.WEBHOOK_SECRET))
        self.assertFalse(payments.verify_webhook_signature(
            body, "nope", self.WEBHOOK_SECRET))

    def test_mock_flow_unchanged_without_keys(self):
        cfg = self.client.get("/api/order/payment-config").json
        self.assertFalse(cfg["razorpay_enabled"])
        session, r = self.open_session_and_order("online_mock")
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["payment_status"], "paid")
        self.assertEqual(r.json["status"], "accepted")
        # Razorpay method without keys -> clear 503, order not paid.
        session, r = self.open_session_and_order("razorpay")
        self.assertEqual(r.status_code, 503)

    def test_razorpay_checkout_verify_and_refund(self):
        calls = self.make_razorpay_app()
        session, r = self.open_session_and_order("razorpay")
        self.assertEqual(r.status_code, 201, r.json)
        order = r.json
        self.assertEqual(order["payment_status"], "created")
        self.assertEqual(order["status"], "placed")  # kitchen not fired yet
        checkout = order["checkout"]
        self.assertEqual(checkout["razorpay_order_id"], "order_test123")
        self.assertEqual(checkout["amount_paise"], order["total_paise"])
        self.assertEqual(calls[0][2]["receipt"], f"cafeflow-{order['id']}")

        # Bad signature -> 400 + payment failed.
        bad = self.client.post("/api/order/payments/razorpay/verify", json={
            "order_id": order["id"], "session_id": session["session_id"],
            "razorpay_order_id": "order_test123",
            "razorpay_payment_id": "pay_test123",
            "razorpay_signature": "invalid"})
        self.assertEqual(bad.status_code, 400)

        # Good signature -> captured + accepted (kitchen fires).
        ok = self.client.post("/api/order/payments/razorpay/verify", json={
            "order_id": order["id"], "session_id": session["session_id"],
            "razorpay_order_id": "order_test123",
            "razorpay_payment_id": "pay_test123",
            "razorpay_signature": self.signature("order_test123", "pay_test123")})
        self.assertEqual(ok.status_code, 200, ok.json)
        self.assertEqual(ok.json["payment_status"], "captured")
        self.assertEqual(ok.json["status"], "accepted")

        # Refund: manager denied, owner allowed.
        manager = self.fresh_client("manager")
        self.assertEqual(manager.post(
            f"/api/owner/orders/{order['id']}/refund").status_code, 403)
        owner = self.fresh_client("owner")
        # Food payment is non-refundable (Saumil rule): owner refund blocked.
        refund = owner.post(f"/api/owner/orders/{order['id']}/refund")
        self.assertEqual(refund.status_code, 400, refund.json)
        self.assertIn("non-refundable", refund.json["error"])

    def test_webhook_capture_and_idempotency(self):
        self.make_razorpay_app()
        session, r = self.open_session_and_order("razorpay")
        order_id = r.json["id"]
        payload = {"event": "payment.captured",
                   "payload": {"payment": {"entity": {
                       "id": "pay_wh1", "order_id": "order_test123",
                       "amount": r.json["total_paise"], "status": "captured"}}}}
        body = json.dumps(payload).encode()
        sig = hmac.new(self.WEBHOOK_SECRET.encode(), body,
                       hashlib.sha256).hexdigest()
        headers = {"X-Razorpay-Signature": sig,
                   "x-razorpay-event-id": "evt_test_1",
                   "Content-Type": "application/json"}
        # Bad signature rejected.
        bad = self.client.post("/api/order/payments/razorpay/webhook",
                               data=body, headers={**headers,
                                                   "X-Razorpay-Signature": "x"})
        self.assertEqual(bad.status_code, 400)
        first = self.client.post("/api/order/payments/razorpay/webhook",
                                 data=body, headers=headers)
        self.assertEqual(first.status_code, 200, first.json)
        self.assertTrue(first.json["matched"])
        status = self.client.get(
            f"/api/order/orders/{order_id}/status"
            f"?session_id={session['session_id']}").json
        self.assertEqual(status["payment_status"], "captured")
        self.assertEqual(status["status"], "accepted")
        # Duplicate delivery: no double-apply.
        dup = self.client.post("/api/order/payments/razorpay/webhook",
                               data=body, headers=headers)
        self.assertTrue(dup.json["duplicate"])


class TestThemePacks(B4Base):
    def test_parse_christmas_prompt(self):
        p = themes.parse_theme_prompt(
            "Christmas theme lagao 24-26 Dec 25% off hot chocolate")
        self.assertEqual(p["pack"], "christmas")
        self.assertEqual(p["discount_percent"], 25)
        self.assertEqual(p["effect"], "snowfall")
        self.assertTrue(p["starts_on"].endswith("-12-24"))
        self.assertTrue(p["ends_on"].endswith("-12-26"))

    def test_activate_requires_owner_coupon_and_public_theme(self):
        owner = self.fresh_client("owner")
        prompt = "Christmas theme lagao 24-26 Dec 25% off hot chocolate"
        preview = owner.post("/api/owner/theme/preview", json={"prompt": prompt})
        self.assertEqual(preview.status_code, 200, preview.json)
        # No coupon code -> blocked (owner-only rule).
        blocked = owner.post("/api/owner/theme/activate",
                             json={"prompt": prompt, "coupon_code": ""})
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("owner", blocked.json["error"].lower())
        # Manager cannot activate.
        manager = self.fresh_client("manager")
        self.assertEqual(manager.post("/api/owner/theme/activate", json={
            "prompt": prompt, "coupon_code": "XMAS25"}).status_code, 403)
        # Activate with owner code covering today.
        today = core.today()
        prompt_today = (f"Diwali theme {today.day} "
                        f"{today.strftime('%b')} 20% off coffees")
        r = owner.post("/api/owner/theme/activate",
                       json={"prompt": prompt_today, "coupon_code": "DIWALI20"})
        self.assertEqual(r.status_code, 201, r.json)
        theme = self.client.get("/api/theme").json["theme"]
        self.assertEqual(theme["pack"], "diwali")
        self.assertEqual(theme["coupon_code"], "DIWALI20")
        self.assertIn("--green", theme["vars"])
        # Offer published with the owner code.
        codes = [o["coupon_code"]
                 for o in self.client.get("/api/offers").json["offers"]]
        self.assertIn("DIWALI20", codes)

    def test_auto_revert_after_end_date(self):
        conn = core.connect(self.db_path)
        themes.ensure_theme_schema(conn)
        yesterday = (core.today() - timedelta(days=1)).isoformat()
        day_before = (core.today() - timedelta(days=3)).isoformat()
        conn.execute(
            """INSERT INTO site_themes (pack, prompt, greeting, coupon_code,
               starts_on, ends_on, status, created_at)
               VALUES ('holi', 'test', 'Happy Holi', 'HOLI10', ?, ?, 'active', ?)""",
            (day_before, yesterday, core._now()))
        conn.commit()
        self.assertIsNone(themes.active_theme(conn))
        row = conn.execute("SELECT status FROM site_themes").fetchone()
        self.assertEqual(row["status"], "expired")
        conn.close()


class TestDeadHours(B4Base):
    def test_proposal_and_consent_segment(self):
        owner = self.fresh_client("owner")
        p = owner.get("/api/owner/dead-hours").json
        self.assertIn("quiet_slots", p)
        self.assertGreater(p["segment_size"], 0)
        # Segment is consent-only: opt everyone out -> segment empties.
        conn = core.connect(self.db_path)
        conn.execute("UPDATE customers SET consent_marketing = 0")
        conn.commit()
        self.assertEqual(dead_hours.segment_customers(conn)["total"], 0)
        conn.execute("UPDATE customers SET consent_marketing = 1 "
                     "WHERE visit_count > 0")
        conn.commit(); conn.close()

    def test_approve_requires_coupon_and_creates_campaign(self):
        owner = self.fresh_client("owner")
        blocked = owner.post("/api/owner/dead-hours/approve",
                             json={"coupon_code": ""})
        self.assertEqual(blocked.status_code, 400)
        r = owner.post("/api/owner/dead-hours/approve", json={
            "coupon_code": "STUDY20", "discount_percent": 20,
            "category": "all coffees", "weekday_name": "Tuesday",
            "time": "15:00", "max_recipients": 25})
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["recipients_messaged_mock"], 25)
        conn = core.connect(self.db_path)
        msgs = conn.execute(
            "SELECT COUNT(*) n FROM message_log WHERE campaign_id = ?",
            (r.json["campaign_id"],)).fetchone()["n"]
        self.assertEqual(msgs, 25)
        # Recipients all consented.
        bad = conn.execute(
            """SELECT COUNT(*) n FROM campaign_recipients cr
               JOIN customers c ON c.id = cr.customer_id
               WHERE cr.campaign_id = ? AND c.consent_marketing = 0""",
            (r.json["campaign_id"],)).fetchone()["n"]
        self.assertEqual(bad, 0)
        conn.close()


class TestMessaging(B4Base):
    def test_mock_provider_is_default_and_logs(self):
        conn = core.connect(self.db_path)
        provider = messaging.get_provider({})
        self.assertIsInstance(provider, messaging.MockProvider)
        result = messaging.send_message(conn, "9811111111", "Hello", settings={})
        conn.commit()
        self.assertEqual(result["status"], "mock_sent")
        row = conn.execute(
            "SELECT channel, status FROM message_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual((row["channel"], row["status"]),
                         ("whatsapp_mock", "mock_sent"))
        conn.close()

    def test_cloud_provider_env_gated_and_template(self):
        with self.assertRaises(ValueError):
            messaging.WhatsAppCloudProvider("", "")
        sent = {}

        def transport(url, payload, token):
            sent["url"] = url
            sent["payload"] = payload
            return {"messages": [{"id": "wamid.test"}]}

        provider = messaging.WhatsAppCloudProvider(
            "token-x", "12345", transport=transport)
        conn = core.connect(self.db_path)
        result = provider.send_template(conn, "9811111111", "cafeflow_otp",
                                        ["123456"])
        conn.commit()
        self.assertEqual(result["status"], "sent")
        self.assertEqual(sent["payload"]["to"], "919811111111")
        self.assertEqual(sent["payload"]["template"]["name"], "cafeflow_otp")
        conn.close()

    def test_otp_and_campaign_route_through_mock(self):
        # OTP request logs via mock provider (unchanged demo behaviour).
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": "9811111112"})
        self.assertEqual(r.status_code, 200)
        conn = core.connect(self.db_path)
        row = conn.execute(
            "SELECT channel, body FROM message_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(row["channel"], "whatsapp_mock")
        self.assertIn("sign-in code", row["body"])
        conn.close()


if __name__ == "__main__":
    unittest.main()


class TableAvailabilityTest(unittest.TestCase):
    def setUp(self):
        self.conn = core.connect(":memory:")
        core.init_db(self.conn)
        self.tomorrow = (core.today() + timedelta(days=1)).isoformat()

    def test_table_taken_only_when_reserved(self):
        core.create_reservation(self.conn, "A", "9100000011", self.tomorrow,
                                "19:00", 2, table_code="W2")
        slots = {s["time"]: s for s in
                 core.slot_availability(self.conn, self.tomorrow, "W2")}
        self.assertFalse(slots["19:00"]["table_free"])
        self.assertTrue(slots["20:00"]["table_free"])
        other = {s["time"]: s for s in
                 core.slot_availability(self.conn, self.tomorrow, "W1")}
        self.assertTrue(other["19:00"]["table_free"])

    def test_same_table_double_booking_rejected(self):
        core.create_reservation(self.conn, "A", "9100000012", self.tomorrow,
                                "19:00", 2, table_code="G1")
        with self.assertRaises(core.SlotFullError):
            core.create_reservation(self.conn, "B", "9100000013",
                                    self.tomorrow, "19:00", 4, table_code="G1")

    def test_unknown_table_rejected(self):
        with self.assertRaises(ValueError):
            core.create_reservation(self.conn, "A", "9100000014",
                                    self.tomorrow, "19:00", 2, table_code="Z9")
