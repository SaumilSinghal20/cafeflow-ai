"""Security/bug regression tests (2026-12-30 review fixes)."""
import hashlib
import hmac
import os
import sys
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import seed as seed_mod
import themes
from cafeflow import create_app
from cafeflow.config import DEMO_SECRET_KEY, _demo_default


def sign(order_id, payment_id, secret="rzp_secret"):
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(),
                    hashlib.sha256).hexdigest()


class Base(unittest.TestCase):
    overrides = {}

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        seed_mod.seed(self.db_path, customers=50, force=True).close()
        cfg = {"DB_PATH": self.db_path, "TESTING": True,
               "SECRET_KEY": "test-secret",
               "RATE_RES_IP_PER_HOUR": 1000, "RATE_RES_PHONE_PER_HOUR": 1000,
               "RATE_AUTH_IP_PER_HOUR": 1000,
               "RATE_AUTH_PHONE_PER_HOUR": 1000,
               "RATE_AUTH_VERIFY_PER_HOUR": 1000,
               "RATE_STAFF_LOGIN_PER_HOUR": 1000}
        cfg.update(self.overrides)
        self.app = create_app(cfg)
        self.client = self.app.test_client()
        self.tomorrow = (core.today() + timedelta(days=1)).isoformat()

    def tearDown(self):
        for p in (self.db_path, os.path.join(
                os.path.dirname(self.db_path), ".cafeflow_secret_key")):
            if os.path.exists(p):
                os.remove(p)

    def sign_in(self, phone="9811111111"):
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": phone})
        v = self.client.post("/api/auth/customer/verify", json={
            "phone": phone, "code": r.json["demo_code"], "name": "Guest"})
        self.assertEqual(v.status_code, 200, v.json)
        return v.json["customer"]

    def staff(self, username="owner", password="cafeflow-demo"):
        r = self.client.post("/api/staff/login", json={
            "username": username, "password": password})
        self.assertEqual(r.status_code, 200, r.json)

    def open_session(self, phone="9811111111", label="W2"):
        conn = core.connect(self.db_path)
        token = conn.execute(
            "SELECT qr_token FROM cafe_tables WHERE label=?",
            (label,)).fetchone()[0]
        conn.close()
        r = self.client.post("/api/order/session", json={
            "table_label": label, "token": token,
            "name": "Guest", "phone": phone})
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def item(self, name="Cappuccino"):
        items = self.client.get("/api/order/menu").json["items"]
        return next(i for i in items if i["name"] == name)


class TestSecretAndDemoDefault(Base):
    overrides = {"SECRET_KEY": DEMO_SECRET_KEY, "IS_RENDER": True,
                 "DEMO_MODE": False}

    def test_public_fallback_secret_not_used_on_render(self):
        self.assertNotEqual(self.app.config["SECRET_KEY"], DEMO_SECRET_KEY)
        self.assertGreaterEqual(len(self.app.config["SECRET_KEY"]), 32)

    def test_forged_owner_cookie_with_public_secret_rejected(self):
        # Forge a session cookie signed with the repo-public fallback.
        forge = create_app({"DB_PATH": self.db_path, "TESTING": True,
                            "SECRET_KEY": DEMO_SECRET_KEY})
        fc = forge.test_client()
        with fc.session_transaction() as sess:
            sess["owner"] = True
            sess["staff_role"] = "owner"
            sess["staff_username"] = "owner"
        cookie = fc.get_cookie("cafeflow_session")
        self.client.set_cookie("cafeflow_session", cookie.value)
        r = self.client.get("/api/owner/metrics")
        self.assertEqual(r.status_code, 401)

    def test_demo_default_off_on_render_on_locally(self):
        with mock.patch.dict(os.environ, {"RENDER": "true"}, clear=False):
            os.environ.pop("CAFEFLOW_DEMO_MODE", None)
            self.assertFalse(_demo_default())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(_demo_default())
        with mock.patch.dict(os.environ,
                             {"CAFEFLOW_DEMO_MODE": "1", "RENDER": "true"}):
            self.assertTrue(_demo_default())


class TestConfirmUnpaid(Base):
    overrides = {"DEMO_MODE": False}

    def test_token_booking_cannot_confirm_unpaid(self):
        with self.client.session_transaction() as sess:
            sess["customer_id"] = 1
            sess["customer_phone"] = "9811111111"
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": "9811111111", "date": self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": "W2"})
        self.assertEqual(r.status_code, 201, r.json)
        self.assertNotIn("demo_confirm_code", r.json)
        conn = core.connect(self.db_path)
        code = conn.execute("SELECT confirm_code FROM reservations WHERE id=?",
                            (r.json["id"],)).fetchone()[0]
        conn.close()
        c = self.client.post(f"/api/reservations/{r.json['id']}/confirm",
                             json={"confirm_code": code})
        self.assertEqual(c.status_code, 400)
        self.assertIn("pending", c.json["error"].lower())


class TestSessionTokenAndMock(Base):
    def test_guessed_session_id_cannot_order_status_service(self):
        s = self.open_session()
        self.assertIn(".", s["session_id"])  # unguessable credential
        guessed = s["session_id"].split(".")[0]
        for ref in (guessed, "1", "2"):
            r = self.client.post("/api/order/orders", json={
                "session_id": ref,
                "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
                "payment_method": "cash_counter",
                "idempotency_key": uuid.uuid4().hex})
            self.assertEqual(r.status_code, 400, (ref, r.json))
            r = self.client.post("/api/order/service-request", json={
                "session_id": ref, "kind": "water"})
            self.assertEqual(r.status_code, 400)
        ok = self.client.post("/api/order/orders", json={
            "session_id": s["session_id"],
            "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
            "payment_method": "cash_counter",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(ok.status_code, 201, ok.json)
        leak = self.client.get(
            f"/api/order/orders/{ok.json['id']}/status?session_id={guessed}")
        self.assertEqual(leak.status_code, 404)


class TestMockRejectedWithRazorpay(Base):
    overrides = {"RAZORPAY_KEY_ID": "rzp_test_x",
                 "RAZORPAY_KEY_SECRET": "rzp_secret"}

    def test_online_mock_rejected_when_razorpay_on(self):
        s = self.open_session()
        r = self.client.post("/api/order/orders", json={
            "session_id": s["session_id"],
            "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
            "payment_method": "online_mock",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 400)
        self.assertIn("mock", r.json["error"].lower())


class TestMockRejectedDemoOff(Base):
    overrides = {"DEMO_MODE": False}

    def test_online_mock_rejected_demo_off(self):
        # Session via staff-fetched QR token still works (real QR path).
        s = self.open_session()
        r = self.client.post("/api/order/orders", json={
            "session_id": s["session_id"],
            "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
            "payment_method": "online_mock",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 400)


class RazorpayBase(Base):
    overrides = {"RAZORPAY_KEY_ID": "rzp_test_x",
                 "RAZORPAY_KEY_SECRET": "rzp_secret",
                 "RAZORPAY_TRANSPORT": None}

    def setUp(self):
        self.counter = [0]

        def transport(method, path, payload):
            self.counter[0] += 1
            return {"id": f"order_{self.counter[0]}",
                    "amount": payload["amount"]}
        self.overrides = dict(self.overrides,
                              RAZORPAY_TRANSPORT=transport)
        super().setUp()

    def checkout(self, phone, table="W2", items=None, day=None):
        self.sign_in(phone)
        return self.client.post("/api/checkout/reservation", json={
            "name": "Guest", "phone": phone, "date": day or self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": table,
            "items": items or [], "idempotency_key": uuid.uuid4().hex})

    def pay(self, cid, **kw):
        return self.client.post(f"/api/checkout/{cid}/pay", json=kw)


class TestPayTokenBinding(RazorpayBase):
    def test_one_payment_cannot_confirm_two_bookings(self):
        r1 = self.checkout("9811111111", table="W2")
        self.assertEqual(r1.status_code, 201, r1.json)
        rid1 = r1.json["reservation_id"]
        o1 = self.client.post(f"/api/reservations/{rid1}/pay-token",
                              json={"action": "create_order"})
        self.assertEqual(o1.status_code, 200, o1.json)
        oid1 = o1.json["razorpay_order_id"]
        paid = self.client.post(f"/api/reservations/{rid1}/pay-token", json={
            "razorpay_order_id": oid1, "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(oid1, "pay_1")})
        self.assertEqual(paid.status_code, 200, paid.json)
        # Second booking, replay same payment/order: rejected.
        r2 = self.checkout("9822222222", table="W3")
        rid2 = r2.json["reservation_id"]
        replay = self.client.post(f"/api/reservations/{rid2}/pay-token", json={
            "razorpay_order_id": oid1, "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(oid1, "pay_1")})
        self.assertEqual(replay.status_code, 400)
        # Even with its own order, reusing payment id is rejected.
        o2 = self.client.post(f"/api/reservations/{rid2}/pay-token",
                              json={"action": "create_order"})
        oid2 = o2.json["razorpay_order_id"]
        reuse = self.client.post(f"/api/reservations/{rid2}/pay-token", json={
            "razorpay_order_id": oid2, "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(oid2, "pay_1")})
        self.assertEqual(reuse.status_code, 400)


class TestFailedThenRetry(RazorpayBase):
    def test_failed_checkout_retry_success_captures(self):
        r = self.checkout("9811111111")
        cid = r.json["checkout_id"]
        o = self.pay(cid, action="create_order")
        oid = o.json["razorpay_order_id"]
        bad = self.pay(cid, razorpay_order_id=oid,
                       razorpay_payment_id="pay_bad",
                       razorpay_signature="wrong")
        self.assertEqual(bad.status_code, 400)
        # Retry: new order, good signature -> captured, recorded.
        o2 = self.pay(cid, action="create_order")
        self.assertEqual(o2.status_code, 200, o2.json)
        oid2 = o2.json["razorpay_order_id"]
        good = self.pay(cid, razorpay_order_id=oid2,
                        razorpay_payment_id="pay_good",
                        razorpay_signature=sign(oid2, "pay_good"))
        self.assertEqual(good.status_code, 200, good.json)
        self.assertEqual(good.json["status"], "captured")
        self.assertEqual(good.json["reservation_status"], "confirmed")
        conn = core.connect(self.db_path)
        row = conn.execute(
            "SELECT status, gateway_payment_id FROM checkout_payments "
            "WHERE id=?", (cid,)).fetchone()
        conn.close()
        self.assertEqual(tuple(row), ("captured", "pay_good"))


class TestOtherBugs(Base):
    def test_preorder_without_table_rejected_no_phantom_w2(self):
        self.sign_in()
        r = self.client.post("/api/checkout/reservation", json={
            "name": "Guest", "phone": "9811111111", "date": self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": None,
            "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 400)
        self.assertIn("table", r.json["error"].lower())
        conn = core.connect(self.db_path)
        n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)

    def test_redeem_requires_login_and_own_phone(self):
        anon = self.client.post("/api/redeem", json={
            "coupon_code": "WEEKEND20", "phone": "9811111111"})
        self.assertEqual(anon.status_code, 401)
        self.sign_in("9811111111")
        other = self.client.post("/api/redeem", json={
            "coupon_code": "WEEKEND20", "phone": "9899999999"})
        self.assertEqual(other.status_code, 403)
        own = self.client.post("/api/redeem", json={
            "coupon_code": "WEEKEND20", "phone": "9811111111"})
        self.assertEqual(own.status_code, 200, own.json)

    def test_xff_spoof_ignored_without_trusted_proxy(self):
        from cafeflow.auth import client_ip
        with self.app.test_request_context(
                headers={"X-Forwarded-For": "1.2.3.4"},
                environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            self.assertEqual(client_ip(), "9.9.9.9")
        self.app.config["TRUSTED_PROXY_HOPS"] = 1
        with self.app.test_request_context(
                headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"},
                environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            # Spoofed prefix ignored; proxy-appended last entry wins.
            self.assertEqual(client_ip(), "5.6.7.8")

    def test_checkin_autofires_preorder(self):
        self.sign_in()
        r = self.client.post("/api/checkout/reservation", json={
            "name": "Guest", "phone": "9811111111", "date": self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": "W2",
            "items": [{"menu_item_id": self.item()["id"], "qty": 1}],
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 201, r.json)
        paid = self.client.post(
            f"/api/checkout/{r.json['checkout_id']}/pay",
            json={"method": "mock"})
        self.assertEqual(paid.status_code, 200, paid.json)
        pin = paid.json["checkin_pin"]
        # Move slot to today/now so check-in window is open.
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET date=?, time=? WHERE id=?",
                     (core.today().isoformat(),
                      core.cafe_now().strftime("%H:%M"),
                      r.json["reservation_id"]))
        conn.commit()
        conn.close()
        self.staff("cashier", "cashier-demo")
        ci = self.client.post("/api/counter/check-in", json={
            "reference": paid.json["booking_reference"], "pin": pin})
        self.assertEqual(ci.status_code, 200, ci.json)
        self.assertEqual(ci.json["preorders_fired"], 1)
        conn = core.connect(self.db_path)
        status = conn.execute(
            "SELECT status FROM orders WHERE reservation_id=?",
            (r.json["reservation_id"],)).fetchone()[0]
        conn.close()
        self.assertEqual(status, "accepted")  # kitchen queue, no Fire press


class TestDates(unittest.TestCase):
    def test_weekend_on_sunday_is_today(self):
        sun = date(2026, 12, 27)
        self.assertEqual(sun.weekday(), 6)
        self.assertEqual(themes._parse_dates("this weekend", None, today=sun),
                         (sun, sun))
        sat = date(2026, 12, 26)
        self.assertEqual(themes._parse_dates("this weekend", None, today=sat),
                         (sat, sat + timedelta(days=1)))
        wed = date(2026, 12, 23)
        self.assertEqual(themes._parse_dates("this weekend", None, today=wed),
                         (date(2026, 12, 26), date(2026, 12, 27)))

    def test_cross_year_range(self):
        self.assertEqual(
            themes._parse_dates("30 Dec - 2 Jan", None,
                                today=date(2026, 12, 29)),
            (date(2026, 12, 30), date(2027, 1, 2)))

    def test_impossible_date_handled(self):
        with self.assertRaises(themes.ThemeError):
            themes._parse_dates("28-30 Feb", None, today=date(2026, 12, 29))


if __name__ == "__main__":
    unittest.main()
