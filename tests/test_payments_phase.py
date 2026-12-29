"""Payment phase: unified checkout, token deduction, one coupon,
welcome-once, combined table+food, food-only non-refundable, seat lock."""
import os
import sys
import unittest
import uuid
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
from test_api import ApiTestBase


class TestPaymentsPhase(ApiTestBase):
    def menu_item(self, name="Cappuccino"):
        items = self.client.get("/api/order/menu").json["items"]
        return next(i for i in items if i["name"] == name)

    def checkout(self, phone, day, items=None, coupon=None, codes=None,
                 table="W2", time="19:00", party=2, key=None):
        self.sign_in(phone)
        body = {"name": "Guest", "phone": phone, "date": day, "time": time,
                "party_size": party, "table_code": table,
                "items": items or [],
                "idempotency_key": key or uuid.uuid4().hex}
        if coupon:
            body["coupon_code"] = coupon
        if codes:
            body["coupon_codes"] = codes
        return self.client.post("/api/checkout/reservation", json=body)

    def pay(self, checkout_id):
        return self.client.post(f"/api/checkout/{checkout_id}/pay",
                                json={"method": "mock"})

    def test_welcome_issued_once_and_used_once(self):
        cust = self.sign_in("9820000001")
        w = cust["welcome_coupon"]
        self.assertTrue(w["code"].startswith("WELCOME-"))
        self.assertEqual(w["percent"], 15)
        # Sign in again: same code, never a second welcome.
        cust2 = self.sign_in("9820000001")
        self.assertEqual(cust2["welcome_coupon"]["code"], w["code"])
        item = self.menu_item()
        r = self.checkout("9820000001", self.tomorrow,
                          items=[{"menu_item_id": item["id"], "qty": 2}],
                          coupon=w["code"])
        self.assertEqual(r.status_code, 201, r.json)
        # 2x cappuccino: subtotal, 15% capped 150, GST on taxable.
        subtotal = item["price_paise"] * 2
        discount = min(15000, round(subtotal * 0.15))
        food = subtotal - discount + round((subtotal - discount) * 0.05)
        self.assertEqual(r.json["food"]["discount_paise"], discount)
        self.assertEqual(r.json["token_amount_paise"], 0)  # food confirms seat
        self.assertEqual(r.json["amount_payable_paise"], food)
        paid = self.pay(r.json["checkout_id"])
        self.assertEqual(paid.status_code, 200, paid.json)
        self.assertEqual(paid.json["reservation_status"], "confirmed")
        self.assertTrue(paid.json.get("checkin_pin"))  # PIN fires pre-order at check-in
        me = self.client.get("/api/auth/customer/me").json["customer"]
        self.assertEqual(me["welcome_coupon"]["status"], "used")
        # Second use rejected.
        day2 = (core.today() + timedelta(days=2)).isoformat()
        r2 = self.checkout("9820000001", day2,
                           items=[{"menu_item_id": item["id"], "qty": 1}],
                           coupon=w["code"], table="W3")
        self.assertEqual(r2.status_code, 400)
        self.assertIn("only once", r2.json["error"])

    def test_one_coupon_per_bill_enforced(self):
        item = self.menu_item()
        r = self.checkout("9820000002", self.tomorrow,
                          items=[{"menu_item_id": item["id"], "qty": 1}],
                          codes=["WEEKEND20", "WELCOME-ABC123"])
        self.assertEqual(r.status_code, 400)
        self.assertIn("Only one coupon", r.json["error"])

    def test_combined_same_day_food_only_and_kitchen_upcoming(self):
        now = core.cafe_now()
        slot = next((t for t in core.TIME_SLOTS
                     if t > now.strftime("%H:%M")), None)
        if not slot:
            self.skipTest("no slots left today IST")
        item = self.menu_item("Basque Cheesecake")
        r = self.checkout("9820000003", core.today().isoformat(),
                          items=[{"menu_item_id": item["id"], "qty": 1}],
                          time=slot, table="C1")
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["token_amount_paise"], 0)
        self.assertEqual(r.json["amount_payable_paise"],
                         r.json["food"]["total_paise"])
        paid = self.pay(r.json["checkout_id"])
        self.assertEqual(paid.json["reservation_status"], "confirmed")
        self.login()
        # login as owner also works for kitchen queue (owner role)
        q = self.client.get("/api/kitchen/orders").json
        self.assertEqual(q["upcoming_count"], 1)
        self.assertEqual(q["upcoming_preorders"][0]["table_label"], "C1")
        oid = q["upcoming_preorders"][0]["id"]
        fired = self.client.post(f"/api/kitchen/orders/{oid}/fire")
        self.assertEqual(fired.json["status"], "accepted")

    def test_seat_lock_blocks_second_and_expiry_releases(self):
        item = self.menu_item()
        key = uuid.uuid4().hex
        r1 = self.checkout("9820000004", self.tomorrow,
                           items=[{"menu_item_id": item["id"], "qty": 1}],
                           key=key)
        self.assertEqual(r1.status_code, 201, r1.json)
        # Same customer resume: same hold, not extended, no duplicate.
        r1b = self.checkout("9820000004", self.tomorrow,
                            items=[{"menu_item_id": item["id"], "qty": 1}],
                            key=key)
        self.assertEqual(r1b.json["checkout_id"], r1.json["checkout_id"])
        self.assertEqual(r1b.json["hold_expires_at"],
                         r1.json["hold_expires_at"])
        # Second customer cannot book/checkout same table+slot during hold.
        r2 = self.checkout("9820000005", self.tomorrow,
                           items=[{"menu_item_id": item["id"], "qty": 1}])
        self.assertEqual(r2.status_code, 409)
        # Expire hold: seat + welcome released, pay rejected, rebook works.
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET hold_expires_at="
                     "'2000-01-01T00:00:00' WHERE id=?",
                     (r1.json["reservation_id"],))
        conn.commit(); conn.close()
        late = self.client.post(
            f"/api/checkout/{r1.json['checkout_id']}/pay",
            json={"method": "mock"})
        # session is second customer now; sign back in as first
        self.sign_in("9820000004")
        late = self.client.post(
            f"/api/checkout/{r1.json['checkout_id']}/pay",
            json={"method": "mock"})
        self.assertEqual(late.status_code, 409)
        r3 = self.checkout("9820000005", self.tomorrow,
                           items=[{"menu_item_id": item["id"], "qty": 1}])
        self.assertEqual(r3.status_code, 201, r3.json)

    def test_token_deduction_and_excess_credit_on_qr_bill(self):
        # Future booking token paid, check in, QR bill smaller than token.
        r = self.checkout("9820000006", self.tomorrow, items=[])
        self.assertEqual(r.status_code, 201, r.json)
        paid = self.pay(r.json["checkout_id"])
        pin = paid.json["checkin_pin"]
        # Move reservation to today, slot 10 min ago (inside 30-min
        # check-in grace at any time of day) so deduction applies.
        from datetime import timedelta as _td
        slot = (core.cafe_now() - _td(minutes=10)).strftime("%H:%M")
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET date=?, time=? WHERE id=?",
                     (core.today().isoformat(), slot,
                      r.json["reservation_id"]))
        conn.commit(); conn.close()
        self.login()
        ci = self.client.post("/api/counter/check-in", json={
            "reference": r.json["confirmation_code"], "pin": pin})
        self.assertEqual(ci.status_code, 200, ci.json)
        token = self.table_token("W2")
        sess = self.client.post("/api/order/session", json={
            "table_label": "W2", "token": token, "name": "Guest",
            "phone": "9820000006"})
        item = self.menu_item("Butter Croissant")
        order = self.client.post("/api/order/orders", json={
            "session_id": sess.json["session_id"],
            "items": [{"menu_item_id": item["id"], "qty": 1}],
            "payment_method": "cash_counter",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(order.status_code, 201, order.json)
        bill = item["price_paise"] + round(item["price_paise"] * 0.05)
        self.assertEqual(order.json["booking_token_adjustment_paise"], bill)
        self.assertEqual(order.json["total_paise"], 0)  # never below 0
        self.assertEqual(order.json["token_excess_paise"], 30000 - bill)

    def test_food_only_non_refundable_after_kitchen_accept(self):
        token = self.table_token("W3")
        sess = self.client.post("/api/order/session", json={
            "table_label": "W3", "token": token, "name": "Guest",
            "phone": "9820000007"})
        item = self.menu_item()
        order = self.client.post("/api/order/orders", json={
            "session_id": sess.json["session_id"],
            "items": [{"menu_item_id": item["id"], "qty": 1}],
            "payment_method": "online_mock",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(order.json["status"], "accepted")
        self.assertTrue(order.json["non_refundable"])
        self.login()
        refund = self.client.post(
            f"/api/owner/orders/{order.json['id']}/refund")
        self.assertEqual(refund.status_code, 400)
        self.assertIn("non-refundable", refund.json["error"])

    def test_cancel_food_non_refundable_token_only_refund(self):
        item = self.menu_item()
        r = self.checkout("9820000008", self.tomorrow,
                          items=[{"menu_item_id": item["id"], "qty": 1}],
                          table="G1", party=4)
        paid = self.pay(r.json["checkout_id"])
        self.assertEqual(paid.status_code, 200, paid.json)
        cancel = self.client.post(
            f"/api/auth/customer/reservations/{r.json['reservation_id']}/cancel")
        self.assertEqual(cancel.status_code, 200, cancel.json)
        # Table+food took no token; food is non-refundable -> refund 0.
        self.assertEqual(cancel.json["refund_amount_paise"], 0)
        self.assertEqual(cancel.json["food_refund_paise"], 0)
        # Future table-ONLY token: early cancel refunds token.
        r2 = self.checkout("9820000010", self.tomorrow, items=[],
                           table="W1")
        self.assertEqual(r2.json["token_amount_paise"], 30000)
        self.pay(r2.json["checkout_id"])
        c2 = self.client.post(
            f"/api/auth/customer/reservations/{r2.json['reservation_id']}/cancel")
        self.assertEqual(c2.json["refund_amount_paise"], 30000)

    def test_admin_payments_and_welcome_settings(self):
        self.login()
        r = self.client.get("/api/owner/payments")
        self.assertEqual(r.status_code, 200, r.json)
        self.assertIn("token_report", r.json)
        s = self.client.post("/api/owner/settings", json={
            "welcome_enabled": False, "welcome_percent": 20,
            "welcome_cap_paise": 20000})
        self.assertEqual(s.json["welcome_enabled"], False)
        self.assertEqual(s.json["welcome_percent"], 20)
        cust = self.sign_in("9820000009")
        self.assertIsNone(cust["welcome_coupon"])


if __name__ == "__main__":
    unittest.main()


class TestDiscretionaryTokenRefund(ApiTestBase):
    def staff_client(self, username, password):
        c = self.app.test_client()
        r = c.post("/api/owner/login",
                   json={"username": username, "password": password})
        self.assertEqual(r.status_code, 200, r.json)
        return c

    def test_manager_refunds_kept_token_with_audit_cashier_403(self):
        # Future table-only token paid, then marked kept (late/no-show).
        self.sign_in("9820000020")
        r = self.client.post("/api/checkout/reservation", json={
            "name": "Guest", "phone": "9820000020", "date": self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": "W2",
            "items": [], "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 201, r.json)
        rid = r.json["reservation_id"]
        self.client.post(f"/api/checkout/{r.json['checkout_id']}/pay",
                         json={"method": "mock"})
        conn = core.connect(self.db_path)
        conn.execute("UPDATE reservations SET token_status='kept' WHERE id=?",
                     (rid,))
        conn.commit(); conn.close()
        cashier = self.staff_client("cashier", "cashier-demo")
        denied = cashier.post(f"/api/owner/reservations/{rid}/refund-token",
                              json={"reason": "guest request"})
        self.assertEqual(denied.status_code, 403)
        kitchen = self.staff_client("kitchen", "kitchen-demo")
        self.assertEqual(kitchen.post(
            f"/api/owner/reservations/{rid}/refund-token",
            json={"reason": "guest request"}).status_code, 403)
        manager = self.staff_client("manager", "manager-demo")
        no_reason = manager.post(
            f"/api/owner/reservations/{rid}/refund-token", json={})
        self.assertEqual(no_reason.status_code, 400)
        ok = manager.post(f"/api/owner/reservations/{rid}/refund-token",
                          json={"reason": "Regular guest, genuine emergency"})
        self.assertEqual(ok.status_code, 200, ok.json)
        self.assertEqual(ok.json["refund_amount_paise"], 30000)
        self.assertTrue(ok.json["mock_refund"])
        again = manager.post(f"/api/owner/reservations/{rid}/refund-token",
                             json={"reason": "again"})
        self.assertEqual(again.status_code, 409)
        payments = manager.get("/api/owner/payments").json
        audit = payments["token_refunds"][0]
        self.assertEqual(audit["staff_username"], "manager")
        self.assertEqual(audit["amount_paise"], 30000)
        self.assertIn("emergency", audit["reason"])
