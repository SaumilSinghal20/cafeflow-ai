"""Sale surfacing: owner dish offers/coupons impossible to miss.

Backend sale feed drives homepage strip, hero pill, offers cards,
menu/QR 'On offer today' rail and checkout near-minimum hint.
"""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
from test_coupon_builder import CouponBuilderBase

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


def read_static(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class TestSaleFeed(CouponBuilderBase):
    def test_weekend20_coupon_in_sale_feed_everywhere(self):
        cafe = self.client.get("/api/cafe").json
        self.assertTrue(cafe["sale"]["has_sale"])
        codes = [c["coupon_code"] for c in cafe["sale"]["coupons"]]
        self.assertIn("WEEKEND20", codes)
        offers = self.client.get("/api/offers").json
        self.assertIn("WEEKEND20",
                      [c["coupon_code"] for c in offers["sale"]["coupons"]])
        menu = self.client.get("/api/order/menu").json
        self.assertIn("WEEKEND20",
                      [c["coupon_code"] for c in menu["sale"]["coupons"]])

    def test_dish_offer_enriched_in_feed(self):
        cheese = self.item("Basque Cheesecake")  # ₹360
        self.login()
        today = core.today()
        r = self.client.post("/api/owner/dish-offers", json={
            "menu_item_id": cheese["id"], "offer_price_rupees": 250,
            "starts_on": today.isoformat(),
            "ends_on": (today + timedelta(days=3)).isoformat()})
        self.assertIn(r.status_code, (200, 201), r.json)
        sale = self.client.get("/api/cafe").json["sale"]
        dish = [d for d in sale["dish_offers"]
                if d["name"] == "Basque Cheesecake"]
        self.assertEqual(len(dish), 1)
        d = dish[0]
        self.assertEqual(d["price_paise"], 25000)
        self.assertEqual(d["original_price_paise"], 36000)
        self.assertEqual(d["save_paise"], 11000)
        self.assertEqual(d["save_percent"], 31)
        self.assertTrue(d["img"])
        # QR menu feed carries it too, with CDN photo.
        qr = self.client.get("/api/order/menu").json["sale"]
        self.assertEqual(qr["dish_offers"][0]["name"], "Basque Cheesecake")
        self.assertTrue(qr["dish_offers"][0]["img"].startswith("http"))

    def test_coupon_eligible_names_and_min_cap_in_feed(self):
        latte = self.item("Taj Spanish Iced Latte")
        self.create_coupon("SALE10", {
            "discount_type": "percent", "discount_percent": 10,
            "eligible_type": "items", "eligible_item_ids": [latte["id"]],
            "min_order_rupees": 499, "max_discount_rupees": 150})
        sale = self.client.get("/api/cafe").json["sale"]
        c = next(c for c in sale["coupons"] if c["coupon_code"] == "SALE10")
        self.assertEqual(c["eligible_item_names"], ["Taj Spanish Iced Latte"])
        self.assertEqual(c["min_order_paise"], 49900)
        self.assertEqual(c["max_discount_paise"], 15000)

    def test_expired_dish_offer_not_in_feed(self):
        cheese = self.item("Basque Cheesecake")
        self.login()
        past = core.today() - timedelta(days=5)
        r = self.client.post("/api/owner/dish-offers", json={
            "menu_item_id": cheese["id"], "offer_price_rupees": 250,
            "starts_on": past.isoformat(),
            "ends_on": (past + timedelta(days=1)).isoformat()})
        self.assertIn(r.status_code, (200, 201), r.json)
        sale = self.client.get("/api/cafe").json["sale"]
        self.assertEqual(
            [d for d in sale["dish_offers"]
             if d["name"] == "Basque Cheesecake"], [])


class TestSaleFrontendMarkers(unittest.TestCase):
    def test_homepage_strip_pill_rail_hint(self):
        html = read_static("index.html")
        for marker in ('id="saleStrip"', 'id="saleRail"', 'id="saleDismiss"',
                       'id="onOfferRail"', 'id="preorderOfferHint"',
                       'id="heroOffer" href="#offers"'):
            self.assertIn(marker, html)
        # Strip sits under hero, before floor plan.
        self.assertLess(html.index('id="saleStrip"'), html.index('id="floor"'))
        js = read_static("app.js")
        for marker in ("renderSale", "saleDishCard", "saleCouponCard",
                       "renderOnOfferRail", "updateOfferHint",
                       "cafeflow-sale-dismissed", "Add ${money(more)} more",
                       "qualifies for", "On offer today"):
            self.assertIn(marker, js)

    def test_qr_rail_and_hint(self):
        html = read_static("order.html")
        self.assertIn('id="onOfferRail"', html)
        self.assertIn('id="offerHint"', html)
        self.assertLess(html.index('id="onOfferRail"'),
                        html.index('id="catTabs"'))
        js = read_static("order.js")
        for marker in ("renderOnOfferRail", "updateOfferHint",
                       "data-use-coupon", "On offer today"):
            self.assertIn(marker, js)

    def test_admin_preview(self):
        html = read_static("admin.html")
        self.assertIn('id="salePreviewCoupon"', html)
        self.assertIn('id="salePreviewDish"', html)
        js = read_static("admin.js")
        self.assertIn("renderSalePreviewCoupon", js)
        self.assertIn("renderSalePreviewDish", js)

    def test_no_vibe_coded_sale_styling(self):
        css = read_static("styles.css")
        sale_css = css[css.index("/* Sale surfacing"):]
        self.assertNotIn("linear-gradient", sale_css)
        self.assertNotIn("rotate(", sale_css)


if __name__ == "__main__":
    unittest.main()
