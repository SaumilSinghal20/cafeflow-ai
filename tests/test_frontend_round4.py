import pathlib, re, subprocess, unittest

APP = pathlib.Path(__file__).parent.parent / "static" / "app.js"
CSS = pathlib.Path(__file__).parent.parent / "static" / "styles.css"
HTML = pathlib.Path(__file__).parent.parent / "static" / "index.html"

class Round4Frontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = APP.read_text(); cls.css = CSS.read_text(); cls.html = HTML.read_text()

    def test_confirmation_card_present(self):
        self.assertIn('id="confirmationCard"', self.html)
        self.assertIn("showConfirmation(r, seatPreference)", self.js)
        self.assertIn("Cancel booking", self.js)
        self.assertIn("Booking reference", self.js)

    def test_no_auto_highlight_after_booking(self):
        self.assertIn("clearSelection: true, bookedTime: r.time", self.js)
        self.assertIn('"Booked by you"', self.js)

    def test_heading_shows_date(self):
        self.assertIn('"Times for " + selectedTable.id', self.js)
        self.assertIn('"Today, "', self.js)
        self.assertIn('"Tomorrow, "', self.js)

    def test_focus_ring_keyboard_only(self):
        self.assertIn("button:focus:not(:focus-visible)", self.css)
        self.assertIn(":focus-visible", self.css)

    def test_past_slots_disabled_ist_afternoon(self):
        # Extract istNowMinutes/slotIsPast and run with mocked 13:00 IST.
        m = re.search(r"function istNowMinutes\(\).*?\n}\nconst SLOT_LEAD_MIN.*?function slotIsPast\(date, time\) \{.*?\n\}",
                      self.js, re.S)
        self.assertIsNotNone(m, "slotIsPast block not found")
        # istNowMinutes may be defined with different shape; fall back to whole-file check
        script = """
global.window = {};
global.Date = class extends Date {
  constructor(...a){ super(...(a.length?a:["2026-12-26T13:00:00+05:30"])); }
  static now(){ return new Date("2026-12-26T13:00:00+05:30").getTime(); }
};
""" + m.group(0) + """
const today = new Date().toLocaleDateString("en-CA", {timeZone:"Asia/Kolkata"});
console.log(today, slotIsPast(today,"10:00"), slotIsPast(today,"13:00"),
            slotIsPast(today,"14:00"), slotIsPast("2026-12-27","10:00"));
"""
        out = subprocess.run(["node","-e",script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("2026-12-26 true true false false", out.stdout)

    def test_future_date_not_reset_and_token_guard(self):
        self.assertIn("if (!dateInput.value || dateInput.value < todayIst)", self.js)
        self.assertIn("future-date bookings need a token", self.js)
        self.assertNotIn("Token payment pending", self.js)  # round 5: single CTA
        self.assertNotIn("your booking confirms instantly", self.js)

if __name__ == "__main__":
    unittest.main()
