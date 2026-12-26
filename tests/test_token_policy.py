"""Booking policy: same-day free, future-date token, 7-day window."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
from test_api import ApiTestBase


class TestTokenPolicy(ApiTestBase):
    def book_raw(self, phone, day, party=2, time="19:00"):
        self.sign_in(phone)
        return self.client.post("/api/reservations", json={
            "name": "Guest", "phone": phone, "date": day, "time": time,
            "party_size": party, "table_code": "W2"})

    def test_future_date_holds_until_token_paid(self):
        r = self.book_raw("9810000001", self.tomorrow)
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["status"], "hold")
        self.assertTrue(r.json["token_required"])
        self.assertEqual(r.json["token_amount_paise"], 30000)
        paid = self.client.post(
            f"/api/reservations/{r.json['id']}/pay-token",
            json={"method": "mock"})
        self.assertEqual(paid.status_code, 200, paid.json)
        self.assertEqual(paid.json["status"], "confirmed")
        self.assertEqual(paid.json["token_status"], "paid")

    def test_future_large_party_token_500(self):
        r = self.book_raw("9810000002", self.tomorrow, party=5)
        self.assertEqual(r.json["token_amount_paise"], 50000)

    def test_same_day_free_no_token(self):
        # Pick a slot safely later today IST; if none, tomorrow logic covers.
        now = core.cafe_now()
        slot = next((t for t in core.TIME_SLOTS
                     if t > now.strftime("%H:%M")), None)
        if not slot:
            self.skipTest("no slots left today IST")
        r = self.book_raw("9810000003", core.today().isoformat(), time=slot)
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["status"], "confirmed")
        self.assertEqual(r.json["token_amount_paise"], 0)

    def test_window_today_plus_7_allowed_plus_8_rejected(self):
        d7 = (core.today() + timedelta(days=7)).isoformat()
        r = self.book_raw("9810000004", d7)
        self.assertEqual(r.status_code, 201, r.json)
        self.assertTrue(r.json["token_required"])
        d8 = (core.today() + timedelta(days=8)).isoformat()
        r = self.book_raw("9810000005", d8)
        self.assertEqual(r.status_code, 400)
        self.assertIn("7 days ahead", r.json["error"])
        avail = self.client.get(f"/api/availability?date={d8}")
        self.assertEqual(avail.status_code, 400)

    def test_hold_expiry_releases_and_blocks_payment(self):
        r = self.book_raw("9810000006", self.tomorrow)
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["status"], "hold")
        rid = r.json["id"]
        # While held, W2 19:00 tomorrow is taken.
        avail = self.client.get(f"/api/availability?date={self.tomorrow}").json
        slot = next(x for x in avail["slots"] if x["time"] == "19:00")
        self.assertIn("W2", slot["taken_tables"])
        # Let the hold timer run out.
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET hold_expires_at='2000-01-01T00:00:00' WHERE id=?", (rid,))
        conn.commit(); conn.close()
        # Pay button path: payment on expired hold is rejected.
        paid = self.client.post(f"/api/reservations/{rid}/pay-token",
                                json={"method": "mock"})
        self.assertEqual(paid.status_code, 400)
        self.assertIn("expired", paid.json["error"].lower())
        # Table released: slot free again, status expired in DB.
        avail = self.client.get(f"/api/availability?date={self.tomorrow}").json
        slot = next(x for x in avail["slots"] if x["time"] == "19:00")
        self.assertNotIn("W2", slot["taken_tables"])
        conn = core.connect(self.db_path)
        row = conn.execute("SELECT status FROM reservations WHERE id=?",
                           (rid,)).fetchone()
        conn.close()
        self.assertEqual(row["status"], "expired")
        # Another guest can now book the same table/slot.
        r2 = self.book_raw("9810000016", self.tomorrow)
        self.assertEqual(r2.status_code, 201, r2.json)
        self.assertEqual(r2.json["status"], "hold")
        self.assertTrue(r2.json["token_required"])

    def test_cancel_future_refunds_token(self):
        r = self.book_raw("9810000007", self.tomorrow)
        rid = r.json["id"]
        self.client.post(f"/api/reservations/{rid}/pay-token",
                         json={"method": "mock"})
        c = self.client.post(
            f"/api/auth/customer/reservations/{rid}/cancel", json={})
        self.assertEqual(c.status_code, 200, c.json)
        self.assertEqual(c.json["token_status"], "refunded")
        self.assertTrue(c.json["refund_due"])

    def test_owner_token_settings(self):
        self.login()
        s = self.client.get("/api/owner/settings").json
        self.assertEqual(s["token_small_paise"], 30000)
        r = self.client.post("/api/owner/settings",
                             json={"token_small_paise": 20000,
                                   "token_late_policy": "credit"})
        self.assertEqual(r.json["token_small_paise"], 20000)
        self.assertEqual(r.json["token_late_policy"], "credit")


if __name__ == "__main__":
    unittest.main()
