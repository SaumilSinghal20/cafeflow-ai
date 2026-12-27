"""Portal-zoom hero rolled back (2026-12-27): fast photo hero, no video."""
import pathlib, unittest

ROOT = pathlib.Path(__file__).parent.parent
HTML = (ROOT / "static" / "index.html").read_text()
JS = (ROOT / "static" / "app.js").read_text()
CSS = (ROOT / "static" / "styles.css").read_text()

class HeroRollback(unittest.TestCase):
    def test_no_portal_anywhere(self):
        for name, text in [("html", HTML), ("js", JS), ("css", CSS)]:
            self.assertNotIn("portal", text.lower(), name)
        self.assertFalse((ROOT / "static" / "portal-video.js").exists())

    def test_fast_photo_hero_restored(self):
        self.assertIn('id="heroImg"', HTML)
        self.assertIn("12389014", HTML)
        self.assertIn('data-fallback="hero"', HTML)
        self.assertIn('class="hero-panel"', HTML)
        self.assertIn('id="saleStrip"', HTML)

    def test_homepage_payload_bounded(self):
        # index was 68KB with inline poster; portal-video.js alone was 846KB
        self.assertLess(len(HTML), 40_000)

if __name__ == "__main__":
    unittest.main()
