"""Inbound WhatsApp webhook tests: signature, intents, TwiML escaping."""
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import seed as seed_mod
import whatsapp_inbound as wa_in
from cafeflow import create_app

URL = "https://cafeflow-ai.onrender.com/api/whatsapp/inbound"
TOKEN = "test-auth-token"


def signed(params, token=TOKEN, url=URL):
    return {"X-Twilio-Signature": wa_in.twilio_signature(token, url, params)}


class InboundBase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        conn = seed_mod.seed(self.db_path, customers=50, force=True)
        conn.close()
        self.app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                               "TWILIO_AUTH_TOKEN": TOKEN})
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def post(self, body, headers=None, from_="whatsapp:+919876543210"):
        params = {"From": from_, "Body": body, "MessageSid": "SM123"}
        return self.client.post(
            "/api/whatsapp/inbound", data=params,
            headers=headers if headers is not None else signed(params))

    def reply_text(self, resp):
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/xml", resp.content_type)
        root = ET.fromstring(resp.get_data(as_text=True))
        self.assertEqual(root.tag, "Response")
        return root.find("Message").text


class TestSignature(InboundBase):
    def test_valid_signature_accepted(self):
        self.assertIn("Menu highlights", self.reply_text(self.post("hi")))

    def test_missing_signature_rejected(self):
        resp = self.post("hi", headers={})
        self.assertEqual(resp.status_code, 403)

    def test_wrong_token_rejected(self):
        params = {"From": "whatsapp:+919876543210", "Body": "hi",
                  "MessageSid": "SM123"}
        resp = self.post("hi", headers=signed(params, token="other"))
        self.assertEqual(resp.status_code, 403)

    def test_tampered_body_rejected(self):
        params = {"From": "whatsapp:+919876543210", "Body": "hi",
                  "MessageSid": "SM123"}
        headers = signed(params)
        resp = self.client.post("/api/whatsapp/inbound",
                                data={**params, "Body": "offer"},
                                headers=headers)
        self.assertEqual(resp.status_code, 403)

    def test_no_token_configured_allows_unsigned(self):
        app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                          "TWILIO_AUTH_TOKEN": ""})
        resp = app.test_client().post(
            "/api/whatsapp/inbound",
            data={"From": "whatsapp:+919876543210", "Body": "hi"})
        self.assertEqual(resp.status_code, 200)


class TestIntents(InboundBase):
    def test_hi_and_menu(self):
        for body in ("hi", "Hello!", "menu please"):
            text = self.reply_text(self.post(body))
            self.assertIn("Menu highlights", text)
            self.assertIn("₹", text)
            self.assertIn("cafeflow-ai.onrender.com", text)

    def test_book_table(self):
        for body in ("book a table", "I want to reserve", "table for 4"):
            text = self.reply_text(self.post(body))
            self.assertIn("#reserve", text)
            self.assertIn("check-in PIN", text)

    def test_order(self):
        text = self.reply_text(self.post("order"))
        self.assertIn("/order", text)

    def test_offer_honest_when_none_live(self):
        conn = core.connect(self.db_path)
        conn.execute("UPDATE offers SET status='draft'")
        conn.commit()
        conn.close()
        text = self.reply_text(self.post("any offer?"))
        self.assertIn("No live offer", text)

    def test_offer_returns_live_coupon(self):
        conn = core.connect(self.db_path)
        core.publish_banner_offer(conn, "20% off coffees today", "WA20")
        conn.commit()
        conn.close()
        text = self.reply_text(self.post("coupon"))
        self.assertIn("WA20", text)

    def test_help_default(self):
        text = self.reply_text(self.post("asdfgh"))
        for cmd in ("MENU", "BOOK", "OFFER", "ORDER"):
            self.assertIn(cmd, text)

    def test_join_code_gets_help_not_error(self):
        # Sandbox join is handled by Twilio; if it reaches us, reply help.
        text = self.reply_text(self.post("join twilio-trial"))
        self.assertIn("MENU", text)


class TestTwimlAndLogging(InboundBase):
    def test_twiml_escapes_xml(self):
        xml = wa_in.twiml('a <b> & "c"')
        root = ET.fromstring(xml)
        self.assertEqual(root.find("Message").text, 'a <b> & "c"')
        self.assertNotIn("<b>", xml)

    def test_inbound_and_outbound_logged_masked(self):
        self.post("menu")
        conn = core.connect(self.db_path)
        rows = conn.execute(
            "SELECT channel, status, detail FROM message_log "
            "WHERE channel LIKE 'whatsapp_inbound%' ORDER BY id").fetchall()
        conn.close()
        self.assertEqual([r["channel"] for r in rows],
                         ["whatsapp_inbound", "whatsapp_inbound_reply"])
        self.assertEqual(rows[0]["status"], "received")
        self.assertEqual(rows[1]["status"], "replied")
        for r in rows:  # phone masked to last 4, token never logged
            self.assertIn("…3210", r["detail"])
            self.assertNotIn("9876543210", r["detail"])
            self.assertNotIn(TOKEN, r["detail"])


if __name__ == "__main__":
    unittest.main()
