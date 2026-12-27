import pathlib, re, subprocess, unittest

ROOT = pathlib.Path(__file__).parent.parent
JS = (ROOT / "static" / "app.js").read_text()
CSS = (ROOT / "static" / "styles.css").read_text()
HTML = (ROOT / "static" / "index.html").read_text()
FB = (ROOT / "static" / "img-fallbacks.js").read_text()

class Round5Frontend(unittest.TestCase):
    def test_image_fallbacks_embedded_and_wired(self):
        # hero poster is inline (portal zoom) — no network, no fallback needed
        self.assertIn('class="portal-poster" src="data:image/jpeg;base64,', HTML)
        self.assertIn('data-fallback="signature"', HTML)
        self.assertIn('/img-fallbacks.js', HTML)
        self.assertIn("data:image/jpeg;base64,", FB)
        self.assertIn("fixBrokenImg", JS)
        self.assertIn('addEventListener("error"', JS)
        self.assertIn("img{background:#2b2118}", CSS)
        # fallback payload stays bounded
        self.assertLess(len(FB), 400_000)

    def test_single_token_cta_and_rule_said_once(self):
        self.assertNotIn("Token payment pending", JS)
        self.assertIn('submitBtn.style.display = "none"', JS)
        self.assertLessEqual(JS.count("adjusted in your bill"), 2)
        self.assertNotIn("adjusted in your bill", HTML)
        self.assertIn("Food payment is non-refundable", JS)
        self.assertIn("No table charge", JS)

    def test_hold_countdown_and_expiry(self):
        self.assertIn("startHoldCountdown", JS)
        self.assertIn("data-hold-countdown", JS)
        self.assertIn('"Seat held for "', JS)
        self.assertIn("showExpiredCard", JS)
        self.assertIn("Book again", JS)
        self.assertIn("showPendingCard", JS)

    def test_date_heading_one_line(self):
        self.assertIn('"Today, " + humanDate(iso)', JS)
        self.assertIn('"Tomorrow, " + humanDate(iso)', JS)
        self.assertNotIn('"Today, " + humanDateFull(iso)', JS)
        self.assertIn(".availability-head{white-space:nowrap", CSS)

    def test_countdown_format_node(self):
        m = re.search(r"function holdDeadline\(r\) \{.*?\n\}\nfunction startHoldCountdown.*?return \(\) => clearInterval\(timer\);\n\}",
                      JS, re.S)
        self.assertIsNotNone(m)
        script = """
const els = [{textContent:""}];
global.document = { querySelectorAll: () => els };
let expired = false;
""" + m.group(0) + """
const soon = new Date(Date.now() + 582000).toISOString();
const stop = startHoldCountdown({hold_expires_at: soon}, () => { expired = true; });
console.log(els[0].textContent);
stop();
const past = new Date(Date.now() - 1000).toISOString();
startHoldCountdown({hold_expires_at: past}, () => { expired = true; });
console.log(els[0].textContent, expired);
"""
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Seat held for 9:42", out.stdout)
        self.assertIn("Seat held for 0:00", out.stdout)

if __name__ == "__main__":
    unittest.main()
