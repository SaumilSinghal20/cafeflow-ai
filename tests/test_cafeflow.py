import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import seed as seed_mod


class CafeFlowTests(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        self.conn = seed_mod.seed(self.db_path, customers=300, force=True)

    def tearDown(self):
        self.conn.close()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    # ---------------------------------------------------------- reservations
    def test_reservation_success_and_confirmation_code(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        r = core.create_reservation(self.conn, "Test User", "9111111111", tomorrow, "19:00", 4)
        self.assertTrue(r["confirmation_code"].startswith("BB-"))
        self.assertEqual(r["status"], "confirmed")

    def test_reservation_double_booking_prevention(self):
        # +30 days is beyond the seeded reservation range (+14), so slot is empty.
        tomorrow = (date.today() + timedelta(days=30)).isoformat()
        # Fill the slot: 40 covers capacity.
        core.create_reservation(self.conn, "A", "9100000001", tomorrow, "20:00", 20)
        core.create_reservation(self.conn, "B", "9100000002", tomorrow, "20:00", 20)
        with self.assertRaises(core.SlotFullError):
            core.create_reservation(self.conn, "C", "9100000003", tomorrow, "20:00", 1)
        # A different slot still works.
        r = core.create_reservation(self.conn, "C", "9100000003", tomorrow, "21:00", 2)
        self.assertEqual(r["status"], "confirmed")

    def test_reservation_past_date_rejected(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            core.create_reservation(self.conn, "A", "9100000009", yesterday, "19:00", 2)

    # ---------------------------------------------- owner-only coupon rule
    def test_banner_publish_without_owner_coupon_blocked(self):
        with self.assertRaises(core.CouponRequiredError):
            core.publish_banner_offer(
                self.conn, "20% off on all coffees this weekend, cozy vibe", "")
        with self.assertRaises(core.CouponRequiredError):
            core.publish_banner_offer(
                self.conn, "20% off on all coffees this weekend, cozy vibe", None)

    def test_banner_publish_with_owner_coupon(self):
        r = core.publish_banner_offer(
            self.conn, "20% off on all coffees this weekend, cozy vibe", "COFFEE20")
        self.assertEqual(r["coupon_code"], "COFFEE20")
        self.assertEqual(r["discount_percent"], 20)
        codes = [o["coupon_code"] for o in core.list_public_offers(self.conn)]
        # Live now or scheduled for the weekend; either way it exists in DB.
        row = self.conn.execute(
            "SELECT * FROM offers WHERE coupon_code='COFFEE20'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["banner_prompt"],
                         "20% off on all coffees this weekend, cozy vibe")

    def test_campaign_without_owner_coupon_blocked(self):
        with self.assertRaises(core.CouponRequiredError):
            core.create_inactive_campaign(self.conn, "Win back", 45, "", 20)

    def test_duplicate_coupon_code_rejected(self):
        core.publish_banner_offer(self.conn, "10% off desserts today", "SWEET10")
        with self.assertRaises(core.CouponRequiredError):
            core.publish_banner_offer(self.conn, "15% off desserts today", "SWEET10")

    # ------------------------------------------------------------ redemption
    def test_public_coupon_redemption_and_limit(self):
        core.publish_banner_offer(self.conn, "25% off pasta for 7 days", "PASTA25")
        r = core.redeem_coupon(self.conn, "PASTA25", "9222222222")
        self.assertTrue(r["redeemed"])
        self.assertEqual(r["discount_percent"], 25)
        with self.assertRaises(core.RedemptionError):  # per-customer limit = 1
            core.redeem_coupon(self.conn, "PASTA25", "9222222222")

    def test_private_campaign_coupon_eligibility(self):
        result = core.create_inactive_campaign(
            self.conn, "We miss you", 45, "COMEBACK20", 20, max_recipients=10)
        self.assertGreater(result["recipients_messaged_mock"], 0)
        eligible = self.conn.execute(
            """SELECT c.phone FROM campaign_recipients cr
               JOIN customers c ON c.id = cr.customer_id
               WHERE cr.campaign_id = ? LIMIT 1""",
            (result["campaign_id"],)).fetchone()["phone"]
        r = core.redeem_coupon(self.conn, "COMEBACK20", eligible)
        self.assertTrue(r["redeemed"])
        with self.assertRaises(core.RedemptionError):  # not on eligible list
            core.redeem_coupon(self.conn, "COMEBACK20", "9333333333")

    def test_expired_coupon_rejected(self):
        # MORNING15 is seeded expired.
        with self.assertRaises(core.RedemptionError):
            core.redeem_coupon(self.conn, "MORNING15", "9444444444")

    def test_invalid_coupon_rejected(self):
        with self.assertRaises(core.RedemptionError):
            core.redeem_coupon(self.conn, "NOPE123", "9444444444")

    # ------------------------------------------------------- inactive segment
    def test_inactive_segmentation(self):
        seg = core.inactive_customers(self.conn, 45, limit=1000)
        cutoff = (core.today() - timedelta(days=45)).isoformat()  # cafe time IST
        expected = self.conn.execute(
            """SELECT COUNT(*) n FROM customers WHERE consent_marketing=1
               AND visit_count > 0 AND last_visit IS NOT NULL AND last_visit <= ?""", (cutoff,)).fetchone()["n"]
        self.assertEqual(seg["total"], expected)
        for c in seg["customers"]:
            self.assertLessEqual(c["last_visit"], cutoff)
        # Larger threshold => smaller or equal segment.
        self.assertLessEqual(core.inactive_customers(self.conn, 120, limit=0)["total"],
                             seg["total"])

    def test_mock_whatsapp_log_written(self):
        result = core.create_inactive_campaign(
            self.conn, "Win back", 60, "BACK15", 15, max_recipients=5)
        n = self.conn.execute(
            "SELECT COUNT(*) n FROM message_log WHERE campaign_id = ? AND status='mock_sent'",
            (result["campaign_id"],)).fetchone()["n"]
        self.assertEqual(n, result["recipients_messaged_mock"])

    # ------------------------------------------------------------ prompt box
    def test_prompt_recent_reservations(self):
        r = core.answer_owner_query(self.conn, "show recent 5 reservations")
        self.assertEqual(r["intent"], "recent_reservations")
        self.assertEqual(len(r["rows"]), 5)
        self.assertIn("LIMIT 5", r["query_ran"])

    def test_prompt_inactive_customers(self):
        r = core.answer_owner_query(self.conn, "who has not visited in 45 days?")
        self.assertEqual(r["intent"], "inactive_customers")
        self.assertIn("45", r["answer"])

    def test_prompt_feedback_and_rating(self):
        r = core.answer_owner_query(self.conn, "today's feedback and average rating")
        self.assertEqual(r["intent"], "feedback")
        self.assertIn("Average rating today", r["answer"])

    def test_prompt_repeat_vs_new(self):
        r = core.answer_owner_query(self.conn, "repeat vs new customers this month")
        self.assertEqual(r["intent"], "repeat_vs_new")
        self.assertIn("new_customers", r["rows"][0])

    def test_prompt_top_offer_redemptions(self):
        r = core.answer_owner_query(self.conn, "top offer redemptions")
        self.assertEqual(r["intent"], "top_offer_redemptions")
        self.assertEqual(r["rows"][0]["coupon_code"], "WEEKEND20")

    def test_prompt_unknown_gives_help_no_query(self):
        r = core.answer_owner_query(self.conn, "what is the meaning of life")
        self.assertEqual(r["intent"], "help")

    # ------------------------------------------------------------------ misc
    def test_offer_prompt_parser(self):
        p = core.parse_offer_prompt("20% off on all coffees this weekend, cozy vibe")
        self.assertEqual(p["discount_percent"], 20)
        self.assertEqual(p["category"], "all coffees")
        self.assertEqual(p["vibe"], "cozy")
        with self.assertRaises(ValueError):
            core.parse_offer_prompt("big sale coming soon")

    def test_chat_widget_answers(self):
        self.assertIn("open", core.chat_reply(self.conn, "what are your timings?").lower())
        self.assertIn("WEEKEND20", core.chat_reply(self.conn, "any offers?"))
        self.assertIn("team", core.chat_reply(self.conn, "I want to talk to a human"))

    def test_seed_is_synthetic_and_deterministic_size(self):
        n = self.conn.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
        self.assertEqual(n, 300)
        bad = self.conn.execute(
            "SELECT COUNT(*) n FROM customers WHERE email NOT LIKE '%@example.com'"
        ).fetchone()["n"]
        self.assertEqual(bad, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
