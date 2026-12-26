import pathlib, unittest
ROOT = pathlib.Path(__file__).parent.parent
JS = (ROOT / "static" / "app.js").read_text()
CSS = (ROOT / "static" / "styles.css").read_text()

class Round6Frontend(unittest.TestCase):
    def test_held_not_confirmed(self):
        self.assertIn("Hold reference", JS)
        self.assertIn("Not confirmed yet. Pay within the time shown to keep your table.", JS)
        # pending card must not claim a booking reference
        pending = JS.split("function showPendingCard")[1].split("function showExpiredCard")[0]
        self.assertNotIn("Booking reference", pending)
        confirmed = JS.split("function showConfirmation")[1].split("/* ---")[0]
        self.assertIn("Booking reference", confirmed)
        self.assertIn("Table reserved", confirmed)

    def test_card_above_timer_and_pay(self):
        self.assertIn('$("#confirmationCard").after(step)', JS)
        self.assertLess(JS.index("showPendingCard(r, seatPreference);\n      $(\"#confirmationCard\").after(step)"),
                        JS.index('$("#confirmationCard").after(step)'))
        self.assertIn(".token-step{grid-column:1/-1", CSS)

    def test_sticky_scroll_direction_and_padding(self):
        self.assertIn("scroll-hidden", JS)
        self.assertIn(".sticky-reserve.scroll-hidden", CSS)
        self.assertIn("padding-bottom:7.5rem", CSS)
        self.assertIn(".signature{padding-bottom:6.5rem}", CSS)

    def test_date_full_row_no_wrap(self):
        self.assertEqual(JS.count('class="fact-full"><span>Date</span>'), 2)
        self.assertIn(".confirmation-facts .fact-full{grid-column:1/-1}", CSS)
        self.assertIn("white-space:nowrap", CSS.split(".fact-full strong")[1][:60])

    def test_expired_pay_rejection_ui(self):
        self.assertIn("showExpiredCard(r); loadAvailability(f.date); resolve(\"expired\")", JS)

if __name__ == "__main__":
    unittest.main()
