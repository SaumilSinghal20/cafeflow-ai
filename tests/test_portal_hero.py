"""Taj portal-zoom hero: markup, CSS, scrub JS, base64 video asset."""
import base64
import os
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).parent.parent
HTML = (ROOT / "static" / "index.html").read_text()
CSS = (ROOT / "static" / "styles.css").read_text()
JS = (ROOT / "static" / "app.js").read_text()
ASSET = ROOT / "static" / "portal-video.js"


class PortalHero(unittest.TestCase):
    def test_markup_poster_video_caption(self):
        self.assertIn('class="portal-track" id="portalTrack"', HTML)
        self.assertIn('id="portalVideo"', HTML)
        self.assertIn("muted playsinline", HTML)
        self.assertIn('preload="none"', HTML)
        self.assertIn('class="portal-arch"', HTML)
        self.assertIn("Through the arch", HTML)
        # poster is an inline data URI so first paint needs no network
        m = re.search(r'class="portal-poster" src="data:image/jpeg;base64,([A-Za-z0-9+/=]+)"', HTML)
        self.assertIsNotNone(m)
        self.assertLess(len(m.group(1)), 60_000)
        self.assertTrue(base64.b64decode(m.group(1)).startswith(b"\xff\xd8"))
        # existing hero flows untouched
        for keep in ('id="heroOffer"', 'id="heroEyebrow"', 'href="#floor"',
                     'id="reserveForm"', 'id="floorPlan"', 'id="menuRail"'):
            self.assertIn(keep, HTML)

    def test_css_sticky_track_and_reduced_motion(self):
        self.assertIn("body.portal-on .portal-track{height:260svh}", CSS)
        self.assertIn("body.portal-on .hero{position:sticky", CSS)
        self.assertIn(".portal-arch{", CSS)
        self.assertIn("body.portal-video-ready .hero-photo .portal-video{opacity:1}", CSS)
        reduced = CSS.split("@media(prefers-reduced-motion:reduce)")[-1]
        self.assertIn("body.portal-on .portal-track{height:auto}", reduced)

    def test_js_scrub_lazy_and_guards(self):
        self.assertIn("function initPortal()", JS)
        self.assertIn("reducedMotion || saveData", JS)
        self.assertIn('s.src = "/portal-video.js"', JS)
        self.assertIn("video.currentTime = want", JS)
        self.assertIn("portal-copy-gone", JS)
        self.assertIn("video.play()", JS)  # muted attract autoplay at top
        # video asset is NOT loaded eagerly in the page
        self.assertNotIn("portal-video.js", HTML)

    def test_video_asset_is_small_valid_mp4(self):
        self.assertTrue(ASSET.exists())
        self.assertLess(ASSET.stat().st_size, 1_100_000)  # <2MB budget, b64 incl.
        text = ASSET.read_text()
        b64 = "".join(re.findall(r'"([A-Za-z0-9+/=]{40,})"', text))
        raw = base64.b64decode(b64)
        self.assertLess(len(raw), 2_000_000)
        self.assertEqual(raw[4:8], b"ftyp")  # MP4 container
        self.assertIn(b"avc1", raw[:4096])   # H.264 video track

    def test_asset_served_200(self):
        sys.path.insert(0, str(ROOT))
        import seed as seed_mod
        from cafeflow import create_app
        fd, db = tempfile.mkstemp(suffix=".db")
        os.close(fd); os.remove(db)
        seed_mod.seed(db, customers=10, force=True).close()
        try:
            client = create_app({"DB_PATH": db, "TESTING": True,
                                 "SECRET_KEY": "test"}).test_client()
            r = client.get("/portal-video.js")
            self.assertEqual(r.status_code, 200)
            self.assertGreater(len(r.data), 500_000)
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b"portalTrack", home.data)
        finally:
            if os.path.exists(db):
                os.remove(db)


if __name__ == "__main__":
    unittest.main()
