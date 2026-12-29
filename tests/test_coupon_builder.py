"""Coupon Builder v2 + dish highlight/offer + owner delete liberty."""
import os
import sys
import unittest
import uuid
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import coupons
import themes
from test_api import ApiTestBase


class CouponBuilderBase(ApiTestBase):
    def menu(self):
        return self.client.get("/api/order/menu").json["items"]

    def item(self, name):
        return next(i for i in self.menu() if i["name"] == name)

    def create_coupon(self, code, rules, **kw):
        self.login()
        body = {"coupon_code": code, "coupon_rules": rules, **kw}
        r = self.client.post("/api/owner/coupons", json=body)
        self.assertEqual(r.status_code, 201, r.json)
        return r.json

    def qr_order(self, phone, items, coupon=None):
        sess = self.open_session(phone=phone)
        body = {"session_id": sess["session_id"], "items": items,
                "payment_method": "cash_counter",
                "idempotency_key": uuid.uuid4().hex}
        if coupon:
            body["coupon_code"] = coupon
        return self.client.post("/api/order/orders", json=body)


class TestCouponRules(CouponBuilderBase):
    def test_eligible_dish_only_with_cap_and_allocation(self):
        latte = self.item("Taj Spanish Iced Latte")      # ₹320
        cheese = self.item("Basque Cheesecake")          # ₹360
        c = self.create_coupon("LATTE50", {
            "discount_type": "percent", "discount_percent": 50,
            "eligible_type": "items", "eligible_item_ids": [latte["id"]],
            "max_discount_rupees": 100})
        self.assertIn("Taj Spanish Iced Latte", c["terms"])
        self.assertIn("up to ₹100", c["terms"])
        r = self.qr_order("9830000001", [
            {"menu_item_id": latte["id"], "qty": 1},
            {"menu_item_id": cheese["id"], "qty": 1}], coupon="LATTE50")
        self.assertEqual(r.status_code, 201, r.json)
        # 50% of ₹320 = ₹160, capped ₹100; cheesecake gets nothing.
        self.assertEqual(r.json["discount_paise"], 10000)
        alloc = {i["name"]: i["discount_paise"] for i in r.json["items"]}
        self.assertEqual(alloc["Taj Spanish Iced Latte"], 10000)
        self.assertEqual(alloc["Basque Cheesecake"], 0)

    def test_min_order_rejection_clear_error(self):
        latte = self.item("Taj Spanish Iced Latte")
        self.create_coupon("MIN499", {
            "discount_type": "percent", "discount_percent": 10,
            "eligible_type": "items", "eligible_item_ids": [latte["id"]],
            "min_order_rupees": 499, "max_discount_rupees": 150})
        r = self.qr_order("9830000002",
                          [{"menu_item_id": latte["id"], "qty": 1}],
                          coupon="MIN499")
        self.assertEqual(r.status_code, 400)
        self.assertIn("minimum order of ₹499", r.json["error"])
        r2 = self.qr_order("9830000002",
                           [{"menu_item_id": latte["id"], "qty": 2}],
                           coupon="MIN499")
        self.assertEqual(r2.status_code, 201, r2.json)
        self.assertEqual(r2.json["discount_paise"], 6400)  # 10% of 640

    def test_flat_and_category_selection(self):
        self.create_coupon("BAKE100", {
            "discount_type": "flat", "discount_flat_rupees": 100,
            "eligible_type": "categories",
            "eligible_categories": ["Bakes & Desserts"]})
        croissant = self.item("Butter Croissant")  # ₹240 bakes
        capp = self.item("Cappuccino")             # coffee, ineligible
        r = self.qr_order("9830000003", [
            {"menu_item_id": croissant["id"], "qty": 1},
            {"menu_item_id": capp["id"], "qty": 1}], coupon="BAKE100")
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["discount_paise"], 10000)
        r2 = self.qr_order("9830000004",
                           [{"menu_item_id": capp["id"], "qty": 1}],
                           coupon="BAKE100")
        self.assertEqual(r2.status_code, 400)
        self.assertIn("does not apply", r2.json["error"])

    def test_full_discount_needs_confirm_then_free(self):
        cheese = self.item("Basque Cheesecake")
        self.login()
        r = self.client.post("/api/owner/coupons", json={
            "coupon_code": "FREECHEESE",
            "coupon_rules": {"discount_type": "full",
                             "eligible_type": "items",
                             "eligible_item_ids": [cheese["id"]]}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Full discount", r.json["error"])
        self.create_coupon("FREECHEESE", {
            "discount_type": "full", "confirm_full_discount": True,
            "eligible_type": "items", "eligible_item_ids": [cheese["id"]]})
        capp = self.item("Cappuccino")
        r2 = self.qr_order("9830000005", [
            {"menu_item_id": cheese["id"], "qty": 1},
            {"menu_item_id": capp["id"], "qty": 1}], coupon="FREECHEESE")
        self.assertEqual(r2.status_code, 201, r2.json)
        self.assertEqual(r2.json["discount_paise"], cheese["price_paise"])

    def test_prompt_parsing_cases(self):
        self.login()
        r = self.client.post("/api/owner/coupons/parse", json={
            "prompt": "New Year 10% off Taj Spanish Iced Latte only, "
                      "min order 499, max discount 150"})
        self.assertEqual(r.status_code, 200, r.json)
        p = r.json
        self.assertEqual(p["discount_percent"], 10)
        self.assertEqual(p["min_order_paise"], 49900)
        self.assertEqual(p["max_discount_paise"], 15000)
        self.assertEqual(p["eligible_type"], "items")
        self.assertIn("Taj Spanish Iced Latte", p["terms"])
        r2 = self.client.post("/api/owner/coupons/parse", json={
            "prompt": "Diwali full discount on Basque Cheesecake"})
        self.assertEqual(r2.json["discount_type"], "full")
        self.assertTrue(r2.json["needs_full_discount_confirm"])
        self.assertIn("Basque Cheesecake", r2.json["terms"])

    def test_owner_code_still_mandatory(self):
        self.login()
        r = self.client.post("/api/owner/coupons", json={
            "coupon_rules": {"discount_type": "percent",
                             "discount_percent": 10}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("owner", r.json["error"].lower())


class TestHighlightAndDishOffer(CouponBuilderBase):
    def test_highlight_prompt_expiry_and_menu_top(self):
        self.login()
        r = self.client.post("/api/owner/highlights/parse", json={
            "prompt": "highlight Basque Cheesecake this weekend"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["item_name"], "Basque Cheesecake")
        # Deterministic on any weekday: owner-editable preview dates are
        # set to a live window (weekend parsing itself is unit-tested
        # with an injected clock in test_security_fixes).
        payload = dict(r.json)
        payload["starts_on"] = core.today().isoformat()
        payload["ends_on"] = (core.today() + timedelta(days=2)).isoformat()
        created = self.client.post("/api/owner/highlights", json=payload)
        self.assertEqual(created.status_code, 201, created.json)
        items = self.menu()
        self.assertEqual(items[0]["name"], "Basque Cheesecake")
        self.assertTrue(items[0]["highlighted"])
        cafe = self.client.get("/api/cafe").json
        self.assertEqual(cafe["highlight"]["item"]["name"],
                         "Basque Cheesecake")
        # Expired highlight stops showing (queue by date).
        conn = core.connect(self.db_path)
        yesterday = (core.today() - timedelta(days=1)).isoformat()
        conn.execute("UPDATE dish_highlights SET ends_on=?", (yesterday,))
        conn.commit()
        self.assertIsNone(coupons.active_highlight(conn))
        conn.close()
        self.assertFalse(self.menu()[0].get("highlighted")
                         and self.menu()[0]["name"] == "Basque Cheesecake")

    def test_dish_offer_price_then_coupon(self):
        latte = self.item("Taj Spanish Iced Latte")  # ₹320
        self.login()
        r = self.client.post("/api/owner/dish-offers", json={
            "menu_item_id": latte["id"], "offer_price_rupees": 250})
        self.assertEqual(r.status_code, 201, r.json)
        m = self.item("Taj Spanish Iced Latte")
        self.assertEqual(m["price_paise"], 25000)
        self.assertEqual(m["original_price_paise"], 32000)
        self.create_coupon("TENOFF", {
            "discount_type": "percent", "discount_percent": 10,
            "eligible_type": "all"})
        order = self.qr_order("9830000010",
                              [{"menu_item_id": latte["id"], "qty": 1}],
                              coupon="TENOFF")
        self.assertEqual(order.status_code, 201, order.json)
        # Coupon applies AFTER dish offer: 10% of ₹250 = ₹25.
        self.assertEqual(order.json["subtotal_paise"], 25000)
        self.assertEqual(order.json["discount_paise"], 2500)
        line = order.json["items"][0]
        self.assertEqual(line["list_price_paise"], 32000)
        self.assertEqual(line["price_paise"], 25000)
        # Audit recorded.
        mgr = self.client.get("/api/owner/menu-manager").json
        self.assertTrue(any(a["action"] == "created"
                            for a in mgr["dish_offer_audit"]))


class TestThemeGreetingDish(CouponBuilderBase):
    def test_new_year_theme_spotlight_and_terms(self):
        self.login()
        prev = self.client.post("/api/owner/theme/preview", json={
            "prompt": "New Year theme 10% off Taj Spanish Iced Latte only, "
                      "min order 499, max discount 150"})
        self.assertEqual(prev.status_code, 200, prev.json)
        self.assertIn("Happy New Year", prev.json["greeting"])
        self.assertEqual(prev.json["spotlight_dish"]["name"],
                         "Taj Spanish Iced Latte")
        self.assertIn("min order ₹499", prev.json["terms"])
        act = self.client.post("/api/owner/theme/activate", json={
            "prompt": "New Year theme 10% off Taj Spanish Iced Latte only, "
                      "min order 499, max discount 150",
            "coupon_code": "NYLATTE10",
            "coupon_rules": prev.json["coupon_rules"]})
        self.assertEqual(act.status_code, 201, act.json)
        theme = self.client.get("/api/theme").json["theme"]
        self.assertIn("Happy New Year", theme["greeting"])
        self.assertEqual(theme["spotlight_dish"]["name"],
                         "Taj Spanish Iced Latte")
        self.assertEqual(theme["spotlight_dish"]["price_rupees"], 320)
        self.assertIn("up to ₹150", theme["terms"])


class TestDeleteLiberty(CouponBuilderBase):
    def manager_login(self):
        r = self.client.post("/api/owner/login", json={
            "username": "manager", "password": "manager-demo"})
        self.assertEqual(r.status_code, 200, r.json)

    def test_deleted_coupon_rejected_history_preserved(self):
        capp = self.item("Cappuccino")
        c = self.create_coupon("DELME20", {
            "discount_type": "percent", "discount_percent": 20,
            "eligible_type": "all"})
        ok = self.qr_order("9830000020",
                           [{"menu_item_id": capp["id"], "qty": 1}],
                           coupon="DELME20")
        self.assertEqual(ok.status_code, 201, ok.json)
        self.login()
        d = self.client.post(f"/api/owner/coupons/{c['id']}/delete")
        self.assertEqual(d.status_code, 200, d.json)
        bad = self.qr_order("9830000021",
                            [{"menu_item_id": capp["id"], "qty": 1}],
                            coupon="DELME20")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("not active", bad.json["error"])
        # History preserved: order + redemption rows still exist.
        conn = core.connect(self.db_path)
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) n FROM redemptions WHERE phone='9830000020'"
        ).fetchone()["n"], 1)
        self.assertEqual(conn.execute(
            "SELECT status FROM offers WHERE id=?", (c["id"],)
        ).fetchone()["status"], "deleted")
        audit = coupons.list_audit(conn)
        self.assertTrue(any(a["action"] == "deleted"
                            and a["entity_label"] == "DELME20"
                            and a["staff_username"] == "owner"
                            for a in audit))
        conn.close()

    def test_pause_resume_edit_coupon(self):
        capp = self.item("Cappuccino")
        c = self.create_coupon("PAUSE10", {
            "discount_type": "percent", "discount_percent": 10,
            "eligible_type": "all"})
        self.login()
        self.assertEqual(self.client.post(
            f"/api/owner/coupons/{c['id']}/pause").status_code, 200)
        r = self.qr_order("9830000022",
                          [{"menu_item_id": capp["id"], "qty": 1}],
                          coupon="PAUSE10")
        self.assertEqual(r.status_code, 400)
        edited = self.client.post(f"/api/owner/coupons/{c['id']}/edit", json={
            "coupon_rules": {"discount_type": "percent",
                             "discount_percent": 25,
                             "eligible_type": "all",
                             "max_discount_rupees": 50}})
        self.assertEqual(edited.status_code, 200, edited.json)
        self.assertEqual(edited.json["status"], "paused")
        self.assertEqual(self.client.post(
            f"/api/owner/coupons/{c['id']}/resume").status_code, 200)
        r2 = self.qr_order("9830000023",
                           [{"menu_item_id": capp["id"], "qty": 1}],
                           coupon="PAUSE10")
        self.assertEqual(r2.status_code, 201, r2.json)
        self.assertEqual(r2.json["discount_paise"], 5000)  # 25% capped ₹50

    def test_deleted_banner_gone_and_theme_reverts(self):
        self.login()
        prev = self.client.post("/api/owner/banners/design/preview", json={
            "prompt": "New Year banner 10% off Taj Spanish Iced Latte only, "
                      "min order 499, max discount 150",
            "coupon_code": "NYBANNER10", "use_gemini": False})
        self.assertEqual(prev.status_code, 201, prev.json)
        self.assertIn("min order ₹499", prev.json["terms"])
        pub = self.client.post("/api/owner/banners/design/publish", json={
            "template_id": prev.json["id"], "coupon_code": "NYBANNER10",
            "coupon_rules": prev.json["coupon_rules"]})
        self.assertEqual(pub.status_code, 200, pub.json)
        self.assertIsNotNone(self.client.get("/api/banner").json["banner"])
        d = self.client.post(
            f"/api/owner/banners/design/{prev.json['id']}/delete")
        self.assertEqual(d.status_code, 200, d.json)
        self.assertIsNone(self.client.get("/api/banner").json["banner"])
        # Theme delete reverts site.
        act = self.client.post("/api/owner/theme/activate", json={
            "prompt": "New Year theme 10% off coffees",
            "coupon_code": "NYTHEME10"})
        self.assertEqual(act.status_code, 201, act.json)
        self.assertIsNotNone(self.client.get("/api/theme").json["theme"])
        themes_list = self.client.get("/api/owner/themes").json["themes"]
        tid = themes_list[0]["id"]
        d2 = self.client.post(f"/api/owner/themes/{tid}/delete")
        self.assertEqual(d2.status_code, 200, d2.json)
        self.assertTrue(d2.json["was_active"])
        self.assertIsNone(self.client.get("/api/theme").json["theme"])

    def test_manager_cannot_delete(self):
        c = self.create_coupon("GUARD10", {
            "discount_type": "percent", "discount_percent": 10,
            "eligible_type": "all"})
        self.manager_login()
        for url in (f"/api/owner/coupons/{c['id']}/delete",
                    f"/api/owner/coupons/{c['id']}/pause",
                    "/api/owner/coupons",
                    "/api/owner/highlights",
                    "/api/owner/dish-offers"):
            r = self.client.post(url, json={})
            self.assertEqual(r.status_code, 403, (url, r.json))
        # Manager can view lists/audit.
        self.assertEqual(self.client.get(
            "/api/owner/menu-manager").status_code, 200)
        self.assertEqual(self.client.get("/api/owner/audit").status_code, 200)
        self.assertEqual(self.client.get("/api/owner/themes").status_code, 200)


if __name__ == "__main__":
    unittest.main()
