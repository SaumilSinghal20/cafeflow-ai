"""Flask API tests (B1 compatibility + B2 order engine + anti-prank).

Uses Flask test_client against a temp seeded DB. The 22 core tests in
test_cafeflow.py prove service behaviour didn't change in the migration;
these prove the HTTP layer and the new order engine.
"""
import os
import sys
import tempfile
import unittest
import uuid
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import seed as seed_mod
from cafeflow import create_app


class ApiTestBase(unittest.TestCase):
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
        self.tomorrow = (core.today() + timedelta(days=1)).isoformat()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def sign_in(self, phone="9811111111", name="Test Guest"):
        r = self.client.post("/api/auth/customer/request-code", json={"phone": phone})
        self.assertEqual(r.status_code, 200, r.json)
        v = self.client.post("/api/auth/customer/verify", json={
            "phone": phone, "code": r.json["demo_code"], "name": name})
        self.assertEqual(v.status_code, 200, v.json)
        return v.json["customer"]

    def login(self):
        r = self.client.post("/api/owner/login",
                             json={"username": "owner", "password": "cafeflow-demo"})
        self.assertEqual(r.status_code, 200)

    def table_token(self, label="W2"):
        self.login()
        tables = self.client.get("/api/owner/tables").json["tables"]
        return next(t["qr_token"] for t in tables if t["label"] == label)

    def open_session(self, phone="9811111111", name="Test Guest", label="W2"):
        r = self.client.post("/api/order/session", json={
            "table_label": label, "token": self.table_token(label),
            "name": name, "phone": phone})
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def menu_item(self, name):
        items = self.client.get("/api/order/menu").json["items"]
        return next(i for i in items if i["name"] == name)

    def place(self, session_id, items, method="online_mock", coupon=None, key=None):
        return self.client.post("/api/order/orders", json={
            "session_id": session_id, "items": items, "payment_method": method,
            "coupon_code": coupon, "idempotency_key": key or str(uuid.uuid4())})


class TestB1Compatibility(ApiTestBase):
    def test_health_cafe_offers(self):
        self.assertTrue(self.client.get("/api/health").json["ok"])
        cafe = self.client.get("/api/cafe").json
        self.assertEqual(len(cafe["menu"]), 18)
        codes = [o["coupon_code"] for o in self.client.get("/api/offers").json["offers"]]
        self.assertIn("WEEKEND20", codes)

    def test_owner_auth_gate_and_login(self):
        self.assertEqual(self.client.get("/api/owner/metrics").status_code, 401)
        bad = self.client.post("/api/owner/login",
                               json={"username": "owner", "password": "wrong"})
        self.assertEqual(bad.status_code, 401)
        self.login()
        m = self.client.get("/api/owner/metrics").json
        self.assertEqual(m["customers_total"], 300)

    def test_banner_without_owner_coupon_400(self):
        self.login()
        r = self.client.post("/api/owner/banners/publish",
                             json={"prompt": "20% off coffees this weekend",
                                   "coupon_code": ""})
        self.assertEqual(r.status_code, 400)
        self.assertIn("owner", r.json["error"].lower())

    def test_unknown_api_404_json(self):
        r = self.client.get("/api/nope")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.json)


class TestAntiPrankReservations(ApiTestBase):
    def book(self, phone, party=2, time="19:00", day=None, **extra):
        # Booking requires verified phone: sign in as this phone first
        # (honeypot test passes website=... and must still be rejected).
        if "website" not in extra:
            self.sign_in(phone)
        body = {"name": "Guest", "phone": phone, "date": day or self.tomorrow,
                "time": time, "party_size": party}
        body.update(extra)
        r = self.client.post("/api/reservations", json=body)
        # Future-date token policy: pay mock token to confirm (as UI does).
        if r.status_code == 201 and r.json.get("token_required"):
            paid = self.client.post(
                f"/api/reservations/{r.json['id']}/pay-token",
                json={"method": "mock"})
            assert paid.status_code == 200, paid.json
            return paid
        return r

    def test_verified_phone_booking_confirms_immediately(self):
        # Future date: token hold -> mock pay -> confirmed (book() pays).
        r = self.book("9822222222")
        self.assertIn(r.status_code, (200, 201), r.json)
        self.assertEqual(r.json["status"], "confirmed")

    def test_booking_without_signin_rejected_401(self):
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": "9822222223", "date": self.tomorrow,
            "time": "19:00", "party_size": 2})
        self.assertEqual(r.status_code, 401)
        self.assertTrue(r.json["auth_required"])

    def test_one_active_reservation_per_phone_per_day(self):
        self.assertIn(self.book("9833333333", time="18:00").status_code, (200, 201))
        r = self.book("9833333333", time="20:00")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already has a reservation", r.json["error"])

    def test_party_above_free_cap_requires_deposit(self):
        r = self.book("9844444444", party=8)
        self.assertEqual(r.status_code, 402)
        self.assertTrue(r.json["deposit_required"])
        self.assertEqual(r.json["deposit_amount_paise"], 50000)

    def test_walkin_buffer_blocks_free_bookings_at_80_percent(self):
        conn = core.connect(self.db_path)
        conn.execute("DELETE FROM reservations WHERE date=? AND time='15:00'",
                     (self.tomorrow,))
        conn.commit(); conn.close()
        # 40 covers * 80% = 32 free covers (walk-in buffer keeps last 8).
        # 6+6 (large-party cap = 2) then five parties of 4 = 32 exactly.
        for i, party in enumerate([6, 6, 4, 4, 4, 4, 4]):
            r = self.book(f"98555555{i:02d}", party=party, time="15:00")
            self.assertIn(r.status_code, (200, 201), r.json)
        r = self.book("9855555599", party=2, time="15:00")
        self.assertEqual(r.status_code, 409)

    def test_honeypot_rejected(self):
        r = self.book("9866666666", website="http://spam.example")
        self.assertEqual(r.status_code, 400)

    def test_expired_hold_releases_capacity_and_phone(self):
        # Legacy hold path (core-level): expired hold frees the phone.
        conn = core.connect(self.db_path)
        hold = core.create_reservation(conn, "Guest", "9877777777", self.tomorrow,
                                       "17:00", 2, hold_minutes=10)
        conn.execute("UPDATE reservations SET hold_expires_at = '2000-01-01T00:00:00' "
                     "WHERE id = ?", (hold["id"],))
        conn.commit(); conn.close()
        r2 = self.book("9877777777", time="17:00")
        self.assertIn(r2.status_code, (200, 201), r2.json)

    def test_no_show_flag_requires_deposit_next_time(self):
        self.login()
        for offset in (2, 3):
            day = (core.today() + timedelta(days=offset)).isoformat()
            r = self.book("9888888888", day=day)
            self.assertIn(r.status_code, (200, 201), r.json)
            ns = self.client.post(f"/api/owner/reservations/{r.json['id']}/no-show")
            self.assertEqual(ns.status_code, 200)
        r = self.book("9888888888", day=(core.today() + timedelta(days=4)).isoformat())
        self.assertEqual(r.status_code, 402)
        self.assertTrue(r.json["deposit_required"])


class TestOrderEngine(ApiTestBase):
    def test_session_recognises_returning_customer(self):
        s1 = self.open_session()
        self.assertFalse(s1["customer"]["returning"])  # brand-new phone
        # Seeded customer phone 9000000001 has visit history.
        s2 = self.open_session(phone="9000000001", name="Seeded Guest")
        self.assertTrue(s2["customer"]["returning"])
        self.assertGreater(s2["customer"]["visit_count"], 0)

    def test_session_bad_token_rejected(self):
        r = self.client.post("/api/order/session", json={
            "table_label": "W2", "token": "fake", "name": "X", "phone": "9811111111"})
        self.assertEqual(r.status_code, 400)

    def test_order_totals_gst_and_coupon_discount(self):
        s = self.open_session()
        capp = self.menu_item("Cappuccino")          # ₹240
        croi = self.menu_item("Butter Croissant")    # ₹240
        r = self.place(s["session_id"],
                       [{"menu_item_id": capp["id"], "qty": 2},
                        {"menu_item_id": croi["id"], "qty": 1}],
                       coupon="WEEKEND20")           # 20% off coffees only
        self.assertEqual(r.status_code, 201, r.json)
        o = r.json
        self.assertEqual(o["subtotal_paise"], 72000)
        self.assertEqual(o["discount_paise"], 9600)  # 20% of 48000 coffee
        self.assertEqual(o["gst_paise"], round((72000 - 9600) * 0.05))
        self.assertEqual(o["total_paise"], 72000 - 9600 + o["gst_paise"])
        self.assertEqual(o["status"], "accepted")    # online mock auto-paid
        self.assertEqual(o["payment_status"], "paid")
        self.assertIn("wait_range_minutes", o)

    def test_idempotent_double_submit_one_order(self):
        s = self.open_session()
        item = self.menu_item("Cappuccino")
        key = str(uuid.uuid4())
        r1 = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}], key=key)
        r2 = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}], key=key)
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.json["id"], r2.json["id"])
        self.assertTrue(r2.json["idempotent_replay"])

    def test_cash_order_waits_for_staff_accept_then_kitchen_flow(self):
        s = self.open_session()
        item = self.menu_item("Pesto Pasta")
        r = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}],
                       method="cash_counter")
        self.assertEqual(r.json["status"], "placed")
        self.assertEqual(r.json["payment_status"], "pending")
        oid = r.json["id"]
        self.login()
        queue = self.client.get("/api/kitchen/orders").json
        self.assertTrue(any(o["id"] == oid and o["needs_accept"]
                            for o in queue["orders"]))
        # Invalid jump placed -> ready is rejected.
        bad = self.client.post(f"/api/kitchen/orders/{oid}/ready")
        self.assertEqual(bad.status_code, 409)
        for action, expected in [("accept", "accepted"), ("preparing", "preparing"),
                                 ("ready", "ready"), ("served", "served")]:
            resp = self.client.post(f"/api/kitchen/orders/{oid}/{action}")
            self.assertEqual(resp.json["status"], expected, resp.json)
        # Cannot close while cash pending; mark cash, then close.
        self.assertEqual(self.client.post(f"/api/kitchen/orders/{oid}/close").status_code, 409)
        paid = self.client.post(f"/api/counter/orders/{oid}/cash")
        self.assertEqual(paid.json["payment_status"], "paid")
        closed = self.client.post(f"/api/kitchen/orders/{oid}/close")
        self.assertEqual(closed.json["status"], "closed")

    def test_order_status_requires_owning_session(self):
        s = self.open_session()
        item = self.menu_item("Masala Chai")
        r = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}])
        oid = r.json["id"]
        ok = self.client.get(f"/api/order/orders/{oid}/status?session_id={s['session_id']}")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("wait_range_minutes", ok.json)
        leak = self.client.get(f"/api/order/orders/{oid}/status?session_id=99999")
        self.assertEqual(leak.status_code, 404)

    def test_invalid_coupon_and_sold_out_rejected(self):
        s = self.open_session()
        item = self.menu_item("Cappuccino")
        r = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}],
                       coupon="NOPE123")
        self.assertEqual(r.status_code, 400)
        conn = core.connect(self.db_path)
        conn.execute("UPDATE menu_items SET available = 0 WHERE id = ?", (item["id"],))
        conn.commit(); conn.close()
        r = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("sold out", r.json["error"])

    def test_owner_orders_summary(self):
        s = self.open_session()
        item = self.menu_item("Taj Spanish Iced Latte")
        self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}])
        self.login()
        summary = self.client.get("/api/owner/orders").json
        self.assertGreaterEqual(summary["orders_today"], 1)
        self.assertGreater(summary["paid_revenue_paise"], 0)

    def test_kitchen_requires_auth(self):
        self.assertEqual(self.client.get("/api/kitchen/orders").status_code, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestB3FrontendApis(ApiTestBase):
    def test_demo_tables_flag_on(self):
        r = self.client.get("/api/order/demo-tables")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json["demo"])
        self.assertEqual(len(r.json["tables"]), 12)
        self.assertTrue(all(t["qr_token"] for t in r.json["tables"]))

    def test_demo_tables_flag_off_404(self):
        app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                          "SECRET_KEY": "test-secret", "DEMO_MODE": False,
                          "RATE_AUTH_IP_PER_HOUR": 1000,
                          "RATE_AUTH_PHONE_PER_HOUR": 1000})
        r = app.test_client().get("/api/order/demo-tables")
        self.assertEqual(r.status_code, 404)

    def test_menu_images_are_cdn_urls(self):
        items = self.client.get("/api/order/menu").json["items"]
        self.assertEqual(len(items), 18)
        for i in items:
            self.assertTrue(i["img"].startswith("https://images.pexels.com/"), i)

    def test_service_request_lifecycle(self):
        s = self.open_session()
        r = self.client.post("/api/order/service-request",
                             json={"session_id": s["session_id"], "kind": "water"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json["table_label"], "W2")
        # Button mashing = one open request, not five.
        again = self.client.post("/api/order/service-request",
                                 json={"session_id": s["session_id"], "kind": "water"})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json["id"], r.json["id"])
        bad = self.client.post("/api/order/service-request",
                               json={"session_id": s["session_id"], "kind": "sing"})
        self.assertEqual(bad.status_code, 400)
        # Kitchen sees it only when logged in, resolves it, double-resolve 409.
        self.assertEqual(
            self.client.get("/api/kitchen/service-requests").status_code, 200)
        # open_session logged us in via table_token(); a fresh client is 401.
        fresh = self.app.test_client()
        self.assertEqual(fresh.get("/api/kitchen/service-requests").status_code, 401)
        listed = self.client.get("/api/kitchen/service-requests").json
        self.assertEqual(listed["count"], 1)
        done = self.client.post(
            f"/api/kitchen/service-requests/{r.json['id']}/resolve")
        self.assertEqual(done.json["status"], "done")
        self.assertEqual(self.client.post(
            f"/api/kitchen/service-requests/{r.json['id']}/resolve").status_code, 409)
        self.assertEqual(
            self.client.get("/api/kitchen/service-requests").json["count"], 0)

    def test_counter_orders_cash_total(self):
        s = self.open_session()
        item = self.menu_item("Cappuccino")
        r = self.place(s["session_id"],
                       [{"menu_item_id": item["id"], "qty": 1}], method="cash_counter")
        self.assertEqual(r.status_code, 201, r.json)
        fresh = self.app.test_client()
        self.assertEqual(fresh.get("/api/counter/orders").status_code, 401)
        d = self.client.get("/api/counter/orders").json
        self.assertEqual(len(d["cash_pending_orders"]), 1)
        self.assertEqual(d["cash_pending_paise"], r.json["total_paise"])
        self.assertEqual(d["cash_collected_today_paise"], 0)
        self.client.post(f"/api/counter/orders/{r.json['id']}/cash")
        d = self.client.get("/api/counter/orders").json
        self.assertEqual(d["cash_pending_orders"], [])
        self.assertEqual(d["cash_collected_today_paise"], r.json["total_paise"])

    def test_ops_pages_served(self):
        for path, marker in [("/order", "Order from"),
                             ("/kitchen", "Kitchen"),
                             ("/counter", "Counter")]:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn(marker, r.get_data(as_text=True))


class TestCustomerAuth(ApiTestBase):
    def test_signin_flow_me_and_logout(self):
        self.assertEqual(self.client.get("/api/auth/customer/me").status_code, 401)
        cust = self.sign_in("9812341234", "Aarav")
        self.assertEqual(cust["phone"], "9812341234")
        me = self.client.get("/api/auth/customer/me").json["customer"]
        self.assertEqual(me["name"], "Aarav")
        self.client.post("/api/auth/customer/logout")
        self.assertEqual(self.client.get("/api/auth/customer/me").status_code, 401)

    def test_wrong_and_expired_code_rejected(self):
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": "9812341235"})
        code = r.json["demo_code"]
        wrong = "000000" if code != "000000" else "111111"
        v = self.client.post("/api/auth/customer/verify",
                             json={"phone": "9812341235", "code": wrong})
        self.assertEqual(v.status_code, 400)
        self.assertIn("Wrong code", v.json["error"])
        conn = core.connect(self.db_path)
        conn.execute("UPDATE auth_codes SET expires_at = '2000-01-01T00:00:00'")
        conn.commit(); conn.close()
        v = self.client.post("/api/auth/customer/verify",
                             json={"phone": "9812341235", "code": code})
        self.assertEqual(v.status_code, 400)
        self.assertIn("expired", v.json["error"])

    def test_code_attempts_capped_and_hashed_at_rest(self):
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": "9812341236"})
        code = r.json["demo_code"]
        conn = core.connect(self.db_path)
        row = conn.execute("SELECT * FROM auth_codes ORDER BY id DESC").fetchone()
        conn.close()
        self.assertNotIn(code, row["code_hash"])
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.client.post("/api/auth/customer/verify",
                             json={"phone": "9812341236", "code": wrong})
        v = self.client.post("/api/auth/customer/verify",
                             json={"phone": "9812341236", "code": code})
        # Login-hardening lockout: 5 wrong codes -> 429, correct code too.
        self.assertEqual(v.status_code, 429)
        self.assertIn("Too many", v.json["error"])

    def test_demo_code_hidden_when_demo_mode_off(self):
        app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                          "SECRET_KEY": "test-secret", "DEMO_MODE": False,
                          "RATE_AUTH_IP_PER_HOUR": 1000,
                          "RATE_AUTH_PHONE_PER_HOUR": 1000})
        r = app.test_client().post("/api/auth/customer/request-code",
                                   json={"phone": "9812341237"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("demo_code", r.json)

    def test_past_date_and_past_time_rejected(self):
        self.sign_in("9812341238")
        yesterday = (core.today() - timedelta(days=1)).isoformat()
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": "9812341238", "date": yesterday,
            "time": "19:00", "party_size": 2})
        self.assertEqual(r.status_code, 400)
        self.assertIn("past", r.json["error"])
        # Earlier slot today (cafe time IST) also rejected.
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": "9812341238",
            "date": core.today().isoformat(), "time": "10:00", "party_size": 2})
        if core.cafe_now().strftime("%H:%M") >= "10:00":
            self.assertEqual(r.status_code, 400, r.json)

    def test_my_reservations_isolation_and_cancel(self):
        self.sign_in("9812341239", "Owner A")
        r = self.client.post("/api/reservations", json={
            "name": "Owner A", "phone": "9812341239", "date": self.tomorrow,
            "time": "19:00", "party_size": 2})
        self.assertEqual(r.status_code, 201, r.json)
        rid = r.json["id"]
        mine = self.client.get("/api/auth/customer/reservations").json["reservations"]
        self.assertEqual([x["id"] for x in mine], [rid])
        # Another customer cannot see or cancel it.
        self.sign_in("9812341240", "Other B")
        other = self.client.get("/api/auth/customer/reservations").json["reservations"]
        self.assertNotIn(rid, [x["id"] for x in other])
        c = self.client.post(f"/api/auth/customer/reservations/{rid}/cancel")
        self.assertEqual(c.status_code, 404)
        # Owner of the reservation can cancel.
        self.sign_in("9812341239", "Owner A")
        c = self.client.post(f"/api/auth/customer/reservations/{rid}/cancel")
        self.assertEqual(c.json["status"], "cancelled")

    def test_guest_order_still_works_and_history_links_by_phone(self):
        # No sign-in: QR guest ordering stays frictionless.
        s = self.open_session(phone="9812341241", name="Guest Order")
        item = self.menu_item("Cappuccino")
        r = self.place(s["session_id"], [{"menu_item_id": item["id"], "qty": 1}])
        self.assertEqual(r.status_code, 201, r.json)
        # Sign in with same phone later: order appears in account history.
        self.sign_in("9812341241", "Guest Order")
        orders = self.client.get("/api/auth/customer/orders").json["orders"]
        self.assertIn(r.json["id"], [o["id"] for o in orders])

    def test_owner_and_customer_sessions_separate(self):
        self.sign_in("9812341242")
        # Customer session does not grant owner access.
        self.assertEqual(self.client.get("/api/owner/metrics").status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/api/owner/metrics").status_code, 200)
        # Customer still signed in alongside owner.
        self.assertEqual(self.client.get("/api/auth/customer/me").status_code, 200)


class TestStaffAuthAudit(ApiTestBase):
    """Every owner/kitchen/counter endpoint must 401 unauthenticated."""
    STAFF_ENDPOINTS = [
        ("GET", "/api/owner/metrics"), ("GET", "/api/owner/reservations"),
        ("GET", "/api/owner/feedback"), ("GET", "/api/owner/inactive"),
        ("GET", "/api/owner/messages"), ("POST", "/api/owner/ask"),
        ("POST", "/api/owner/banners/parse"), ("POST", "/api/owner/banners/publish"),
        ("POST", "/api/owner/campaigns"), ("GET", "/api/owner/orders"),
        ("GET", "/api/owner/tables"), ("GET", "/api/owner/reservations/suspicious"),
        ("POST", "/api/owner/reservations/1/no-show"),
        ("POST", "/api/owner/reservations/cancel-source"),
        ("GET", "/api/kitchen/orders"), ("POST", "/api/kitchen/orders/1/accept"),
        ("GET", "/api/kitchen/service-requests"),
        ("POST", "/api/kitchen/service-requests/1/resolve"),
        ("GET", "/api/counter/orders"), ("POST", "/api/counter/orders/1/cash"),
    ]

    def test_all_staff_endpoints_require_auth(self):
        for method, path in self.STAFF_ENDPOINTS:
            r = self.client.open(path, method=method, json={})
            self.assertEqual(r.status_code, 401, f"{method} {path} -> {r.status_code}")

    def test_customer_session_does_not_unlock_staff(self):
        self.sign_in("9812341250")
        for method, path in self.STAFF_ENDPOINTS:
            r = self.client.open(path, method=method, json={})
            self.assertEqual(r.status_code, 401, f"{method} {path} -> {r.status_code}")

    def test_admin_page_served_and_public_page_has_no_owner_panel(self):
        r = self.client.get("/admin")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Owner dashboard", r.get_data(as_text=True))
        home = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('id="ownerPanel"', home)
        self.assertIn('href="/admin"', home)
        # Section order: floor -> reserve -> signature -> menu -> gallery
        # -> offers -> feedback -> contact
        order = [home.index(f'id="{s}"') for s in
                 ["floor", "reserve", "signature", "menu", "gallery",
                  "offers", "feedback", "contact"]]
        self.assertEqual(order, sorted(order))
