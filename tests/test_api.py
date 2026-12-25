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
                               "RATE_RES_PHONE_PER_HOUR": 1000})
        self.client = self.app.test_client()
        self.tomorrow = (date.today() + timedelta(days=30)).isoformat()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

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
        body = {"name": "Guest", "phone": phone, "date": day or self.tomorrow,
                "time": time, "party_size": party}
        body.update(extra)
        return self.client.post("/api/reservations", json=body)

    def test_hold_then_confirm_flow(self):
        r = self.book("9822222222")
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["status"], "hold")
        self.assertIn("demo_confirm_code", r.json)
        bad = self.client.post(f"/api/reservations/{r.json['id']}/confirm",
                               json={"confirm_code": "000000"})
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post(f"/api/reservations/{r.json['id']}/confirm",
                              json={"confirm_code": r.json["demo_confirm_code"]})
        self.assertEqual(ok.json["status"], "confirmed")

    def test_one_active_reservation_per_phone_per_day(self):
        self.assertEqual(self.book("9833333333", time="18:00").status_code, 201)
        r = self.book("9833333333", time="20:00")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already has a reservation", r.json["error"])

    def test_party_above_free_cap_requires_deposit(self):
        r = self.book("9844444444", party=8)
        self.assertEqual(r.status_code, 402)
        self.assertTrue(r.json["deposit_required"])
        self.assertEqual(r.json["deposit_amount_paise"], 50000)

    def test_walkin_buffer_blocks_free_bookings_at_80_percent(self):
        # 40 covers * 80% = 32 free covers (walk-in buffer keeps last 8).
        # 6+6 (large-party cap = 2) then five parties of 4 = 32 exactly.
        for i, party in enumerate([6, 6, 4, 4, 4, 4, 4]):
            r = self.book(f"98555555{i:02d}", party=party, time="20:00")
            self.assertEqual(r.status_code, 201, r.json)
        r = self.book("9855555599", party=2, time="20:00")
        self.assertEqual(r.status_code, 409)

    def test_honeypot_rejected(self):
        r = self.book("9866666666", website="http://spam.example")
        self.assertEqual(r.status_code, 400)

    def test_expired_hold_releases_capacity_and_phone(self):
        r = self.book("9877777777", time="17:00")
        self.assertEqual(r.status_code, 201)
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET hold_expires_at = '2000-01-01T00:00:00' "
                     "WHERE id = ?", (r.json["id"],))
        conn.commit(); conn.close()
        # Same phone can book again: expired hold no longer counts.
        r2 = self.book("9877777777", time="17:00")
        self.assertEqual(r2.status_code, 201, r2.json)

    def test_no_show_flag_requires_deposit_next_time(self):
        self.login()
        for offset in (31, 32):
            day = (date.today() + timedelta(days=offset)).isoformat()
            r = self.book("9888888888", day=day)
            self.assertEqual(r.status_code, 201, r.json)
            self.client.post(f"/api/reservations/{r.json['id']}/confirm",
                             json={"confirm_code": r.json["demo_confirm_code"]})
            ns = self.client.post(f"/api/owner/reservations/{r.json['id']}/no-show")
            self.assertEqual(ns.status_code, 200)
        r = self.book("9888888888", day=(date.today() + timedelta(days=33)).isoformat())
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
