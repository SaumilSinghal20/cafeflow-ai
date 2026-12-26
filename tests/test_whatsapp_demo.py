"""WhatsApp demo integration tests (mocked Meta transport, no real token)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import messaging
import seed as seed_mod
from cafeflow import create_app
from cafeflow import auth as auth_mod


def cloud_settings(transport, **over):
    s = messaging.settings_from_config({})
    s.update({"token": "test-token", "phone_number_id": "123456789",
              "transport": transport})
    s.update(over)
    return s


class WhatsAppDemoBase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        conn = seed_mod.seed(self.db_path, customers=50, force=True)
        conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def conn(self):
        return core.connect(self.db_path)


class TestTemplateOtp(WhatsAppDemoBase):
    def test_otp_template_with_copy_code_button(self):
        sent = []

        def transport(url, payload, token):
            sent.append(payload)
            return {"messages": [{"id": "wamid.1"}]}

        conn = self.conn()
        r = messaging.send_message(
            conn, "9811111111", "code 123456", kind="otp",
            template_params=["123456"],
            settings=cloud_settings(transport, otp_button=True))
        conn.commit()
        self.assertEqual(r["status"], "sent")
        tpl = sent[0]["template"]
        self.assertEqual(tpl["name"], "cafeflow_otp")
        self.assertEqual(tpl["components"][0]["parameters"][0]["text"], "123456")
        btn = tpl["components"][1]
        self.assertEqual((btn["type"], btn["sub_type"]), ("button", "url"))
        self.assertEqual(btn["parameters"][0]["text"], "123456")
        row = conn.execute(
            "SELECT status, detail FROM message_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual((row["status"], row["detail"]), ("sent", "wamid.1"))
        conn.close()

    def test_otp_text_fallback_when_template_fails(self):
        calls = []

        def transport(url, payload, token):
            calls.append(payload["type"])
            if payload["type"] == "template":
                return {"error": {"code": 132001,
                                  "message": "Template does not exist"}}
            return {"messages": [{"id": "wamid.2"}]}

        conn = self.conn()
        r = messaging.send_message(
            conn, "9811111111", "Brew & Bean code: 123456", kind="otp",
            template_params=["123456"],
            settings=cloud_settings(transport, demo_text=True))
        conn.commit()
        self.assertEqual(calls, ["template", "text"])
        self.assertEqual(r["status"], "sent")
        self.assertIn("132001", r["fallback_from_template"])
        rows = conn.execute(
            "SELECT status, detail FROM message_log ORDER BY id").fetchall()
        self.assertEqual(rows[-2]["status"], "failed")
        self.assertIn("Meta error 132001", rows[-2]["detail"])
        conn.close()

    def test_no_fallback_without_demo_text(self):
        def transport(url, payload, token):
            return {"error": {"code": 190, "message": "Token expired"}}

        conn = self.conn()
        r = messaging.send_message(
            conn, "9811111111", "code", kind="otp", template_params=["123456"],
            settings=cloud_settings(transport, demo_text=False))
        self.assertEqual(r["status"], "failed")
        self.assertIn("190", r["detail"])
        self.assertNotIn("test-token", r["detail"])
        conn.close()


class TestDemoGuardAndOffer(WhatsAppDemoBase):
    def test_guard_skips_non_recipients(self):
        calls = []

        def transport(url, payload, token):
            calls.append(payload)
            return {"messages": [{"id": "wamid.3"}]}

        settings = cloud_settings(
            transport, demo_recipients=["919811111111"])
        conn = self.conn()
        blocked = messaging.send_message(conn, "9899999999", "hi",
                                         settings=settings)
        allowed = messaging.send_message(conn, "9811111111", "hi",
                                         settings=settings)
        conn.commit()
        self.assertEqual(blocked["status"], "skipped_demo_guard")
        self.assertEqual(allowed["status"], "sent")
        self.assertEqual(len(calls), 1)  # Meta never called for blocked
        row = conn.execute(
            "SELECT status FROM message_log ORDER BY id LIMIT 1").fetchone()
        self.assertEqual(row["status"], "skipped_demo_guard")
        conn.close()

    def test_offer_template_params(self):
        sent = []

        def transport(url, payload, token):
            sent.append(payload)
            return {"messages": [{"id": "wamid.4"}]}

        conn = self.conn()
        r = messaging.send_message(
            conn, "9811111111", "offer text", kind="offer",
            offer_params=["Asha", "20", "MISSYOU20", "2027-01-10"],
            settings=cloud_settings(transport,
                                    offer_template="cafeflow_offer"))
        self.assertEqual(r["status"], "sent")
        params = [p["text"] for p in
                  sent[0]["template"]["components"][0]["parameters"]]
        self.assertEqual(params, ["Asha", "20", "MISSYOU20", "2027-01-10"])
        conn.close()

    def test_mock_unchanged(self):
        conn = self.conn()
        r = messaging.send_message(conn, "9811111111", "hi", kind="otp",
                                   template_params=["123456"], settings={})
        self.assertEqual(r["status"], "mock_sent")
        conn.close()


class TestAdminEndpoints(WhatsAppDemoBase):
    def setUp(self):
        super().setUp()
        auth_mod._hits.clear()  # suite shares in-memory login rate limiter
        self.app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                               "SECRET_KEY": "test-secret"})
        self.client = self.app.test_client()

    def login(self, user, pw):
        return self.client.post("/api/staff/login",
                                json={"username": user, "password": pw})

    def test_status_and_test_send_owner_only(self):
        self.assertEqual(
            self.client.get("/api/owner/whatsapp/status").status_code, 401)
        self.assertEqual(self.client.post(
            "/api/owner/whatsapp/test",
            json={"phone": "9811111111"}).status_code, 401)
        self.login("manager", "manager-demo")
        self.assertEqual(
            self.client.get("/api/owner/whatsapp/status").status_code, 403)
        self.assertEqual(self.client.post(
            "/api/owner/whatsapp/test",
            json={"phone": "9811111111"}).status_code, 403)
        self.client.post("/api/staff/logout")
        self.login("owner", "cafeflow-demo")
        r = self.client.get("/api/owner/whatsapp/status")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["whatsapp"]["provider"], "whatsapp_mock")
        self.assertFalse(r.json["whatsapp"]["cloud_configured"])
        r = self.client.post("/api/owner/whatsapp/test",
                             json={"phone": "9811111111"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["result"]["status"], "mock_sent")
        r = self.client.post("/api/owner/whatsapp/test", json={"phone": "123"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
