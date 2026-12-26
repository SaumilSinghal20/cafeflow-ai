"""Live coupon preview: QR + reservation pre-order server pricing.

Regression for the QR bill bug where WEEKEND20 showed as applied but the
payable total never changed. Preview, QR order and reservation checkout
must all price through orders.price_cart and agree to the paise.
"""
import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from test_api import ApiTestBase


class TestCouponPreview(ApiTestBase):
    def preview_qr(self, session_id, items, coupon):
        return self.client.post("/api/order/coupon-preview", json={
            "session_id": session_id, "items": items, "coupon_code": coupon})

    def create_coupon(self, code, rules):
        self.login()
        r = self.client.post("/api/owner/coupons", json={
            "coupon_code": code, "coupon_rules": rules})
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def test_weekend20_eligible_coffees_only_and_order_parity(self):
        sess = self.open_session(phone="9841000001")
        capp = self.menu_item("Cappuccino")            # ₹240, eligible
        cheese = self.menu_item("Basque Cheesecake")   # ₹360, ineligible
        pasta = self.menu_item("Alfredo Pasta")        # ₹350, ineligible
        items = [{"menu_item_id": capp["id"], "qty": 2},
                 {"menu_item_id": cheese["id"], "qty": 1},
                 {"menu_item_id": pasta["id"], "qty": 2}]
        r = self.preview_qr(sess["session_id"], items, "WEEKEND20")
        self.assertEqual(r.status_code, 200, r.json)
        p = r.json
        subtotal = (capp["price_paise"] * 2 + cheese["price_paise"]
                    + pasta["price_paise"] * 2)
        self.assertEqual(p["subtotal_paise"], subtotal)
        self.assertEqual(p["eligible_subtotal_paise"], 48000)
        self.assertIn("all coffees", p["coupon_terms"])
        self.assertEqual(p["discount_paise"], 9600)  # 20% of coffees only
        self.assertEqual(p["gst_paise"], round((subtotal - 9600) * 0.05))
        self.assertEqual(p["total_paise"],
                         subtotal - 9600 + p["gst_paise"])
        alloc = {i["name"]: i["discount_paise"] for i in p["items"]}
        self.assertEqual(alloc["Cappuccino"], 9600)
        self.assertEqual(alloc["Basque Cheesecake"], 0)
        self.assertEqual(alloc["Alfredo Pasta"], 0)
        # Preview must not redeem: placing the order still works and the
        # recorded order money matches the preview exactly.
        order = self.place(sess["session_id"], items, coupon="WEEKEND20")
        self.assertEqual(order.status_code, 201, order.json)
        for key in ("subtotal_paise", "discount_paise", "gst_paise",
                    "total_paise", "eligible_subtotal_paise"):
            self.assertEqual(order.json[key], p[key], key)

    def test_cart_change_recalculates_discount(self):
        sess = self.open_session(phone="9841000002")
        capp = self.menu_item("Cappuccino")
        one = self.preview_qr(sess["session_id"],
                              [{"menu_item_id": capp["id"], "qty": 1}],
                              "WEEKEND20").json
        three = self.preview_qr(sess["session_id"],
                                [{"menu_item_id": capp["id"], "qty": 3}],
                                "WEEKEND20").json
        self.assertEqual(one["discount_paise"], 4800)
        self.assertEqual(three["discount_paise"], 14400)
        self.assertEqual(three["total_paise"],
                         72000 - 14400 + round((72000 - 14400) * 0.05))
        # Removing the coupon (no code) restores the undiscounted total.
        plain = self.client.post("/api/order/coupon-preview", json={
            "session_id": sess["session_id"],
            "items": [{"menu_item_id": capp["id"], "qty": 3}]}).json
        self.assertEqual(plain["discount_paise"], 0)
        self.assertEqual(plain["total_paise"], 72000 + round(72000 * 0.05))

    def test_invalid_and_ineligible_coupon_rejected(self):
        sess = self.open_session(phone="9841000003")
        cheese = self.menu_item("Basque Cheesecake")
        bad = self.preview_qr(sess["session_id"],
                              [{"menu_item_id": cheese["id"], "qty": 1}],
                              "NOPE123")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("Invalid coupon", bad.json["error"])
        # WEEKEND20 is coffees-only: cheesecake alone is ineligible.
        ineligible = self.preview_qr(
            sess["session_id"],
            [{"menu_item_id": cheese["id"], "qty": 1}], "WEEKEND20")
        self.assertEqual(ineligible.status_code, 400)
        self.assertIn("does not apply", ineligible.json["error"])

    def test_min_cap_and_full_rules_in_preview(self):
        latte = self.menu_item("Taj Spanish Iced Latte")  # ₹320
        self.create_coupon("PREVIEWCAP", {
            "discount_type": "percent", "discount_percent": 50,
            "eligible_type": "items", "eligible_item_ids": [latte["id"]],
            "min_order_rupees": 499, "max_discount_rupees": 100})
        sess = self.open_session(phone="9841000004")
        below = self.preview_qr(sess["session_id"],
                                [{"menu_item_id": latte["id"], "qty": 1}],
                                "PREVIEWCAP")
        self.assertEqual(below.status_code, 400)
        self.assertIn("minimum order of ₹499", below.json["error"])
        capped = self.preview_qr(sess["session_id"],
                                 [{"menu_item_id": latte["id"], "qty": 2}],
                                 "PREVIEWCAP")
        self.assertEqual(capped.status_code, 200, capped.json)
        # 50% of ₹640 = ₹320, capped at ₹100.
        self.assertEqual(capped.json["discount_paise"], 10000)

        cheese = self.menu_item("Basque Cheesecake")
        self.create_coupon("PREVIEWFREE", {
            "discount_type": "full", "confirm_full_discount": True,
            "eligible_type": "items", "eligible_item_ids": [cheese["id"]]})
        sess2 = self.open_session(phone="9841000005")
        full = self.preview_qr(sess2["session_id"], [
            {"menu_item_id": cheese["id"], "qty": 1},
            {"menu_item_id": latte["id"], "qty": 1}], "PREVIEWFREE")
        self.assertEqual(full.status_code, 200, full.json)
        self.assertEqual(full.json["discount_paise"], cheese["price_paise"])
        self.assertEqual(full.json["gst_paise"],
                         round(latte["price_paise"] * 0.05))

    def test_reservation_preorder_preview_matches_checkout(self):
        self.sign_in("9841000006")
        capp = self.menu_item("Cappuccino")
        cheese = self.menu_item("Basque Cheesecake")
        items = [{"menu_item_id": capp["id"], "qty": 2},
                 {"menu_item_id": cheese["id"], "qty": 1}]
        r = self.client.post("/api/checkout/coupon-preview", json={
            "items": items, "coupon_code": "WEEKEND20"})
        self.assertEqual(r.status_code, 200, r.json)
        p = r.json
        self.assertEqual(p["discount_paise"], 9600)
        checkout = self.client.post("/api/checkout/reservation", json={
            "name": "Guest", "phone": "9841000006", "date": self.tomorrow,
            "time": "19:00", "party_size": 2, "table_code": "W2",
            "items": items, "coupon_code": "WEEKEND20",
            "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(checkout.status_code, 201, checkout.json)
        food = checkout.json["food"]
        for key in ("subtotal_paise", "discount_paise", "gst_paise",
                    "total_paise"):
            self.assertEqual(food[key], p[key], key)
        self.assertEqual(checkout.json["amount_payable_paise"],
                         p["total_paise"])  # food confirms seat, no token

    def test_reservation_preview_requires_signin_and_validates(self):
        capp = self.menu_item("Cappuccino")
        r = self.client.post("/api/checkout/coupon-preview", json={
            "items": [{"menu_item_id": capp["id"], "qty": 1}],
            "coupon_code": "WEEKEND20"})
        self.assertEqual(r.status_code, 401)
        self.sign_in("9841000007")
        bad = self.client.post("/api/checkout/coupon-preview", json={
            "items": [{"menu_item_id": capp["id"], "qty": 1}],
            "coupon_code": "NOPE123"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("Invalid coupon", bad.json["error"])

    def test_frontend_no_vague_coupon_copy_and_visible_apply(self):
        root = os.path.join(os.path.dirname(__file__), "..", "static")
        order_js = open(os.path.join(root, "order.js")).read()
        app_js = open(os.path.join(root, "app.js")).read()
        order_html = open(os.path.join(root, "order.html")).read()
        index_html = open(os.path.join(root, "index.html")).read()
        styles = open(os.path.join(root, "styles.css")).read()
        for text in (order_js, app_js):
            self.assertNotIn("discount applied by kitchen bill", text)
            self.assertNotIn("Final total after coupon", text)
            self.assertNotIn("priced at checkout", text)
            self.assertIn("Applied ✓", text)
            self.assertIn("coupon-preview", text)
        self.assertIn('id="couponApplyBtn">Apply</button>', order_html)
        self.assertIn('id="couponRemoveBtn"', order_html)
        self.assertIn('id="preorderCouponApply">Apply</button>', index_html)
        self.assertIn('id="preorderCouponRemove"', index_html)
        # Dark-mode label contrast fix is present.
        self.assertIn('html[data-theme="dark"] .btn.coupon-apply-btn', styles)


if __name__ == "__main__":
    unittest.main()
