"""Verified check-in + booking-token deduction.

Paid token -> one-time PIN (hashed) -> staff check-in locks credit to
table+phone -> first bill auto-deducts. No PIN / wrong PIN / reused PIN /
expired booking / walk-in at the same table: no deduction.
"""
import os
import sys
import unittest
import uuid
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
from test_api import ApiTestBase

STAFF = {"owner": "cafeflow-demo", "manager": "manager-demo",
         "kitchen": "kitchen-demo", "cashier": "cashier-demo"}


class TestCheckin(ApiTestBase):
    def setUp(self):
        super().setUp()
        # Rate limiter is per-process global; these tests log staff in
        # often and must not exhaust the shared login budget for others.
        from cafeflow import auth as auth_mod
        auth_mod._hits.clear()
        self.addCleanup(auth_mod._hits.clear)

    def book_and_pay(self, phone, day=None, time="19:00", table="W2"):
        self.sign_in(phone)
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": phone, "date": day or self.tomorrow,
            "time": time, "party_size": 2, "table_code": table})
        self.assertEqual(r.status_code, 201, r.json)
        paid = self.client.post(
            f"/api/reservations/{r.json['id']}/pay-token",
            json={"method": "mock"})
        self.assertEqual(paid.status_code, 200, paid.json)
        return paid.json

    def staff_client(self, role):
        c = self.app.test_client()
        r = c.post("/api/staff/login",
                   json={"username": role, "password": STAFF[role]})
        self.assertEqual(r.status_code, 200, r.json)
        return c

    def make_due_today(self, reservation_id):
        """Move a paid booking to today, slot an hour ago (within grace
        is slot+30m, so use a slot 10 minutes ago via direct time edit)."""
        now = core.cafe_now()
        slot = (now - timedelta(minutes=10)).strftime("%H:%M")
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET date=?, time=? WHERE id=?",
                     (core.today().isoformat(), slot, reservation_id))
        conn.commit(); conn.close()

    def order_at(self, phone, table="W2"):
        sess = self.open_session(phone=phone, label=table)
        item = self.menu_item("Pesto Pasta")  # ₹450ish, above token
        r = self.place(sess["session_id"],
                       [{"menu_item_id": item["id"], "qty": 2}])
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def test_pin_issued_hashed_and_shown_once(self):
        paid = self.book_and_pay("9820000001")
        pin = paid["checkin_pin"]
        self.assertRegex(pin, r"^\d{6}$")
        self.assertEqual(paid["checkin_code"],
                         f"CAFEFLOW:{paid['confirmation_code']}:{pin}")
        conn = core.connect(self.db_path)
        row = conn.execute("SELECT * FROM reservations WHERE id=?",
                           (paid["id"],)).fetchone()
        conn.close()
        self.assertNotEqual(row["checkin_pin_hash"], pin)
        self.assertNotIn(pin, row["checkin_pin_hash"])
        # Retry payment: PIN cannot be re-shown (hashed at rest).
        again = self.client.post(
            f"/api/reservations/{paid['id']}/pay-token",
            json={"method": "mock"})
        self.assertNotIn("checkin_pin", again.json)
        self.assertTrue(again.json["checkin_pin_already_issued"])

    def test_checkin_then_bill_deducts_token_once(self):
        paid = self.book_and_pay("9820000002")
        self.make_due_today(paid["id"])
        cashier = self.staff_client("cashier")
        r = cashier.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["token_credit_paise"], 30000)
        order = self.order_at("9820000002")
        self.assertEqual(order["booking_token_adjustment_paise"], 30000)
        self.assertEqual(
            order["total_paise"],
            order["subtotal_paise"] - order["discount_paise"]
            + order["gst_paise"] - 30000)
        # Second bill: credit already spent, no further deduction.
        order2 = self.order_at("9820000002")
        self.assertEqual(order2["booking_token_adjustment_paise"], 0)

    def test_no_checkin_no_deduction_walkin_same_table(self):
        paid = self.book_and_pay("9820000003")
        self.make_due_today(paid["id"])
        # Booking guest orders without checking in: no deduction.
        order = self.order_at("9820000003")
        self.assertEqual(order["booking_token_adjustment_paise"], 0)
        # Even after check-in, a different phone at the same table
        # (someone else sitting there) gets no deduction.
        cashier = self.staff_client("cashier")
        cashier.post("/api/counter/check-in", json={
            "phone": "9820000003", "pin": paid["checkin_pin"]})
        walkin = self.order_at("9820000099")
        self.assertEqual(walkin["booking_token_adjustment_paise"], 0)

    def test_wrong_pin_rejected_and_lockout(self):
        paid = self.book_and_pay("9820000004")
        self.make_due_today(paid["id"])
        cashier = self.staff_client("cashier")
        wrong = "000000" if paid["checkin_pin"] != "000000" else "111111"
        for i in range(core.CHECKIN_MAX_ATTEMPTS):
            r = cashier.post("/api/counter/check-in", json={
                "reference": paid["confirmation_code"], "pin": wrong})
            self.assertIn(r.status_code, (400, 429), r.json)
        # Locked: even the correct PIN is refused during lockout.
        r = cashier.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(r.status_code, 429, r.json)
        order = self.order_at("9820000004")
        self.assertEqual(order["booking_token_adjustment_paise"], 0)

    def test_pin_reuse_rejected(self):
        paid = self.book_and_pay("9820000005")
        self.make_due_today(paid["id"])
        manager = self.staff_client("manager")
        ok = manager.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(ok.status_code, 200, ok.json)
        again = manager.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(again.status_code, 409, again.json)
        self.assertIn("already been used", again.json["error"])

    def test_expired_and_future_bookings_cannot_check_in(self):
        paid = self.book_and_pay("9820000006")
        cashier = self.staff_client("cashier")
        # Future date: check-in not open yet.
        r = cashier.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(r.status_code, 409, r.json)
        # Expired hold / no-show state: refused.
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET status='expired' WHERE id=?",
                     (paid["id"],))
        conn.commit(); conn.close()
        r = cashier.post("/api/counter/check-in", json={
            "reference": paid["confirmation_code"],
            "pin": paid["checkin_pin"]})
        self.assertEqual(r.status_code, 409, r.json)
        # Past grace window today: refused as no-show.
        paid2 = self.book_and_pay("9820000007")
        conn = core.connect(self.db_path)
        conn.execute(
            "UPDATE reservations SET date=?, time='10:00' WHERE id=?",
            (core.today().isoformat(), paid2["id"]))
        conn.commit(); conn.close()
        if core.cafe_now().strftime("%H:%M") > "10:30":
            r = cashier.post("/api/counter/check-in", json={
                "reference": paid2["confirmation_code"],
                "pin": paid2["checkin_pin"]})
            self.assertEqual(r.status_code, 409, r.json)

    def test_role_permissions(self):
        paid = self.book_and_pay("9820000008")
        self.make_due_today(paid["id"])
        body = {"reference": paid["confirmation_code"],
                "pin": paid["checkin_pin"]}
        # Unauthenticated + customer session: 401.
        anon = self.app.test_client()
        self.assertEqual(anon.post("/api/counter/check-in",
                                   json=body).status_code, 401)
        self.assertEqual(self.client.post("/api/counter/check-in",
                                          json=body).status_code, 401)
        # Kitchen role: 403 (counter roles only).
        kitchen = self.staff_client("kitchen")
        self.assertEqual(kitchen.post("/api/counter/check-in",
                                      json=body).status_code, 403)
        self.assertEqual(kitchen.get("/api/counter/checkins").status_code, 403)
        # Owner can check in; list exposes no PIN material.
        owner = self.staff_client("owner")
        listing = owner.get("/api/counter/checkins")
        self.assertEqual(listing.status_code, 200, listing.json)
        self.assertNotIn("checkin_pin", str(listing.json))
        self.assertEqual(owner.post("/api/counter/check-in",
                                    json=body).status_code, 200)


if __name__ == "__main__":
    unittest.main()
