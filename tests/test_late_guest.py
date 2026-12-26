"""Late-arrival reallocation: missed slot + PIN/QR -> staff allot same or
another free table, token credit carries and deducts once; unpaid guests
seated with no credit; no table -> waitlist with credit preserved."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
from test_api import ApiTestBase

STAFF = {"owner": "cafeflow-demo", "manager": "manager-demo",
         "kitchen": "kitchen-demo", "cashier": "cashier-demo"}


class TestLateGuest(ApiTestBase):
    def setUp(self):
        super().setUp()
        from cafeflow import auth as auth_mod
        auth_mod._hits.clear()
        self.addCleanup(auth_mod._hits.clear)

    def book_and_pay(self, phone, table="W2", party=2):
        self.sign_in(phone)
        r = self.client.post("/api/reservations", json={
            "name": "Guest", "phone": phone, "date": self.tomorrow,
            "time": "19:00", "party_size": party, "table_code": table})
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

    def make_missed(self, reservation_id, status="no_show"):
        """Slot was yesterday evening; guest shows up today, late.
        Clear other seeded bookings/orders so availability is known."""
        conn = core.connect(self.db_path)
        conn.execute("DELETE FROM reservations WHERE id!=?",
                     (reservation_id,))
        conn.execute("DELETE FROM order_items")
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM orders")
        conn.execute(
            "UPDATE reservations SET date=?, time='19:00', status=? "
            "WHERE id=?",
            ((core.today() - timedelta(days=1)).isoformat(), status,
             reservation_id))
        conn.commit(); conn.close()

    def order_at(self, phone, table):
        sess = self.open_session(phone=phone, label=table)
        item = self.menu_item("Pesto Pasta")
        r = self.place(sess["session_id"],
                       [{"menu_item_id": item["id"], "qty": 2}])
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def lookup(self, client, paid, pin=None):
        return client.post("/api/counter/late-guest/lookup", json={
            "reference": paid["confirmation_code"],
            "pin": pin if pin is not None else paid["checkin_pin"]})

    def reallocate(self, client, paid, **extra):
        body = {"reference": paid["confirmation_code"],
                "pin": paid["checkin_pin"]}
        body.update(extra)
        return client.post("/api/counter/late-guest/reallocate", json=body)

    def test_late_paid_reallot_other_table_deducts_once(self):
        paid = self.book_and_pay("9830000001", table="W2")
        self.make_missed(paid["id"])
        cashier = self.staff_client("cashier")
        look = self.lookup(cashier, paid)
        self.assertEqual(look.status_code, 200, look.json)
        self.assertTrue(look.json["is_late"])
        self.assertEqual(look.json["token_credit_paise"], 30000)
        codes = [t["table_code"] for t in look.json["available_tables"]]
        self.assertIn("W2", codes)          # same table offered
        self.assertEqual(codes[0], "W2")    # original first
        r = self.reallocate(cashier, paid, table_code="C1")
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["status"], "allotted")
        self.assertEqual(r.json["table_code"], "C1")
        order = self.order_at("9830000001", "C1")
        self.assertEqual(order["booking_token_adjustment_paise"], 30000)
        order2 = self.order_at("9830000001", "C1")
        self.assertEqual(order2["booking_token_adjustment_paise"], 0)
        # Audit trail: original -> new, staff, late minutes.
        conn = core.connect(self.db_path)
        audit = conn.execute(
            "SELECT * FROM reservation_reallocations WHERE reservation_id=?",
            (paid["id"],)).fetchall()
        conn.close()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["original_table_code"], "W2")
        self.assertEqual(audit[0]["new_table_code"], "C1")
        self.assertEqual(audit[0]["staff_username"], "cashier")
        self.assertGreater(audit[0]["late_minutes"], 0)

    def test_late_paid_same_table_and_idempotent_replay(self):
        paid = self.book_and_pay("9830000002", table="W3")
        self.make_missed(paid["id"], status="confirmed")
        manager = self.staff_client("manager")
        r = self.reallocate(manager, paid, table_code="W3")
        self.assertEqual(r.status_code, 200, r.json)
        # Double-tap / second staff, same table: idempotent, no double credit.
        again = self.reallocate(manager, paid, table_code="W3")
        self.assertEqual(again.status_code, 200, again.json)
        self.assertTrue(again.json["idempotent_replay"])
        # Different table after allotment: conflict, PIN cannot re-allot.
        other = self.reallocate(manager, paid, table_code="W1")
        self.assertEqual(other.status_code, 409, other.json)
        order = self.order_at("9830000002", "W3")
        self.assertEqual(order["booking_token_adjustment_paise"], 30000)

    def test_late_unpaid_reallot_no_deduction(self):
        conn = core.connect(self.db_path)
        cur = conn.execute(
            """INSERT INTO reservations (name, phone, date, time, party_size,
               status, confirmation_code, created_at, table_code,
               token_amount_paise, token_status)
               VALUES ('Free Guest','9830000003',?,'19:00',2,'no_show',
                       'BB-FREE01',?,'W1',0,'none')""",
            ((core.today() - timedelta(days=1)).isoformat(), core._now()))
        conn.execute("DELETE FROM reservations WHERE id!=?", (cur.lastrowid,))
        conn.commit(); conn.close()
        cashier = self.staff_client("cashier")
        # Reference alone is not enough without a PIN: phone must match.
        bad = cashier.post("/api/counter/late-guest/lookup", json={
            "reference": "BB-FREE01", "phone": "9000000000"})
        self.assertEqual(bad.status_code, 400, bad.json)
        look = cashier.post("/api/counter/late-guest/lookup", json={
            "reference": "BB-FREE01", "phone": "9830000003"})
        self.assertEqual(look.status_code, 200, look.json)
        self.assertEqual(look.json["token_credit_paise"], 0)
        r = cashier.post("/api/counter/late-guest/reallocate", json={
            "reference": "BB-FREE01", "phone": "9830000003",
            "table_code": "W2"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertIn("normal billing", r.json["message"])
        order = self.order_at("9830000003", "W2")
        self.assertEqual(order["booking_token_adjustment_paise"], 0)

    def test_wrong_pin_and_already_redeemed(self):
        paid = self.book_and_pay("9830000004")
        self.make_missed(paid["id"])
        cashier = self.staff_client("cashier")
        wrong = "000000" if paid["checkin_pin"] != "000000" else "111111"
        r = self.lookup(cashier, paid, pin=wrong)
        self.assertEqual(r.status_code, 400, r.json)
        r = self.reallocate(cashier, paid, pin=wrong, table_code="W2")
        self.assertEqual(r.status_code, 400, r.json)
        # QR string form verifies too.
        look = cashier.post("/api/counter/late-guest/lookup", json={
            "reference": paid["checkin_code"]})
        self.assertEqual(look.status_code, 200, look.json)
        # Already redeemed: refused.
        conn = core.connect(self.db_path)
        conn.execute(
            "UPDATE reservations SET checkin_status='redeemed', "
            "token_credit_order_id=999 WHERE id=?", (paid["id"],))
        conn.commit(); conn.close()
        r = self.lookup(cashier, paid)
        self.assertEqual(r.status_code, 409, r.json)
        self.assertIn("already deducted", r.json["error"])

    def test_no_table_waitlist_preserves_credit_then_allot(self):
        paid = self.book_and_pay("9830000005", table="W2")
        self.make_missed(paid["id"])
        # Occupy every table that fits 2 guests with checked-in guests.
        conn = core.connect(self.db_path)
        for i, code in enumerate(
                ["W1", "W2", "W3", "C1", "C2", "G1", "B1", "B2", "B3"]):
            conn.execute(
                """INSERT INTO reservations (name, phone, date, time,
                   party_size, status, confirmation_code, created_at,
                   table_code, checkin_status)
                   VALUES ('Seated',?,?, '19:00',2,'confirmed',?,?,?,
                           'checked_in')""",
                (f"98400000{i:02d}", core.today().isoformat(),
                 f"BB-SEAT{i}", core._now(), code))
        conn.commit(); conn.close()
        cashier = self.staff_client("cashier")
        look = self.lookup(cashier, paid)
        self.assertEqual(look.status_code, 200, look.json)
        self.assertEqual(look.json["available_tables"], [])
        self.assertIn("waitlist", look.json["message"])
        # Allotting an occupied table is refused inside the transaction.
        r = self.reallocate(cashier, paid, table_code="W2")
        self.assertEqual(r.status_code, 409, r.json)
        r = self.reallocate(cashier, paid, waitlist=True)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["status"], "waitlisted")
        self.assertTrue(r.json["token_preserved"])
        # A table frees up: same PIN still allots, credit intact.
        conn = core.connect(self.db_path)
        conn.execute("DELETE FROM reservations WHERE confirmation_code='BB-SEAT1'")
        conn.commit(); conn.close()
        r = self.reallocate(cashier, paid, table_code="W2")
        self.assertEqual(r.status_code, 200, r.json)
        order = self.order_at("9830000005", "W2")
        self.assertEqual(order["booking_token_adjustment_paise"], 30000)

    def test_role_permissions(self):
        paid = self.book_and_pay("9830000006")
        self.make_missed(paid["id"])
        body = {"reference": paid["confirmation_code"],
                "pin": paid["checkin_pin"]}
        anon = self.app.test_client()
        self.assertEqual(anon.post("/api/counter/late-guest/lookup",
                                   json=body).status_code, 401)
        self.assertEqual(self.client.post(
            "/api/counter/late-guest/reallocate",
            json={**body, "table_code": "W2"}).status_code, 401)
        kitchen = self.staff_client("kitchen")
        self.assertEqual(kitchen.post("/api/counter/late-guest/lookup",
                                      json=body).status_code, 403)
        self.assertEqual(kitchen.post(
            "/api/counter/late-guest/reallocate",
            json={**body, "table_code": "W2"}).status_code, 403)
        owner = self.staff_client("owner")
        self.assertEqual(owner.post("/api/counter/late-guest/lookup",
                                    json=body).status_code, 200)


if __name__ == "__main__":
    unittest.main()
