"""AI Data Assistant + AI Banner Designer tests.

Providers are mocked through the injectable transport — no network, no
real keys. Covers: allowlisted intents (English + Hinglish), permission
matrix, SQL-injection/mutation refusal, PII masking, Groq classification
validation + fallback, Gemini image + pack fallback, banner
preview -> publish -> live -> expire, owner coupon required, redemption
limits, unpublish/rollback.
"""
import base64
import io
import json
import time
import os
import sys
import tempfile
import unittest
import uuid
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ai_providers
import banner_designer
import core
import data_assistant
import messaging
import orders as order_svc
import seed as seed_mod
from cafeflow import create_app

LOGINS = {"owner": ("owner", "cafeflow-demo"),
          "manager": ("manager", "manager-demo"),
          "kitchen": ("kitchen", "kitchen-demo"),
          "cashier": ("cashier", "cashier-demo")}


def groq_transport(intent, **params):
    def transport(url, payload, headers):
        assert "groq.com" in url
        assert headers["Authorization"].startswith("Bearer test-")
        body = {"intent": intent, **params}
        return {"choices": [{"message": {"content": json.dumps(body)}}]}
    return transport


def gemini_transport(url, payload, headers):
    assert "generativelanguage.googleapis.com" in url
    assert headers["x-goog-api-key"].startswith("test-")
    return {"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "image/png", "data": "aGVsbG8="}}]}}]}


class AiBase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        conn = seed_mod.seed(self.db_path, customers=100, force=True)
        order_svc.ensure_order_schema(conn)
        conn.close()
        self.app = create_app({
            "DB_PATH": self.db_path, "TESTING": True,
            "SECRET_KEY": "test-secret", "SEED_CUSTOMERS": 100,
            "RATE_RES_IP_PER_HOUR": 1000, "RATE_RES_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_IP_PER_HOUR": 1000, "RATE_AUTH_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_VERIFY_PER_HOUR": 1000,
            "RATE_STAFF_LOGIN_PER_HOUR": 100000})
        self.client = self.app.test_client()
        self._clients = {}

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def login(self, role, client=None):
        client = client or self.client
        u, p = LOGINS[role]
        r = client.post("/api/staff/login", json={"username": u, "password": p})
        self.assertEqual(r.status_code, 200, r.json)
        return client

    def fresh(self, role=None):
        if not role:
            return self.app.test_client()
        if role not in self._clients:  # login endpoint is rate-limited
            self._clients[role] = self.login(role, self.app.test_client())
        return self._clients[role]

    def place_paid_order(self, phone="9811111111"):
        owner = self.fresh("owner")
        tables = owner.get("/api/owner/tables").json["tables"]
        token = next(t["qr_token"] for t in tables if t["label"] == "W2")
        s = self.client.post("/api/order/session", json={
            "table_label": "W2", "token": token,
            "name": "Test Guest", "phone": phone})
        self.assertEqual(s.status_code, 201, s.json)
        items = self.client.get("/api/order/menu").json["items"]
        latte = next(i for i in items if i["name"] == "Taj Spanish Iced Latte")
        r = self.client.post("/api/order/orders", json={
            "session_id": s.json["session_id"],
            "items": [{"menu_item_id": latte["id"], "qty": 2}],
            "payment_method": "online_mock",
            "idempotency_key": str(uuid.uuid4())})
        self.assertIn(r.status_code, (200, 201), r.json)
        return r.json

    def ask(self, query, role="owner", **kw):
        return self.fresh(role).post(
            "/api/owner/ask", json={"query": query, **kw})


class TestDataAssistant(AiBase):
    def test_intents_english_and_hinglish(self):
        self.place_paid_order()
        cases = {
            "aaj ki sales kitni hui?": "sales_summary",
            "show today's transactions": "transactions",
            "token payments this week": "token_payments",
            "refunds and credits last 7 days": "refunds_credits",
            "aaj ki bookings dikhao": "bookings",
            "no-shows and late guests": "no_shows_late",
            "top selling items this month": "top_items",
            "repeat customers kaun hai": "repeat_customers",
            "coupon redemptions": "coupon_redemptions",
            "kitchen orders pending": "kitchen_orders",
            "staff actions today": "staff_actions",
            "overview report": "overview",
        }
        for query, intent in cases.items():
            r = self.ask(query)
            self.assertEqual(r.status_code, 200, (query, r.json))
            self.assertEqual(r.json["intent"], intent, query)
            self.assertTrue(r.json["read_only"])
            self.assertIn("date_range", r.json)
            self.assertTrue(r.json["query_ran"])
        sales = self.ask("aaj ki sales kitni hui?").json
        self.assertIn("₹", sales["answer"])
        self.assertGreater(sales["rows"][0]["paid_paise"], 0)
        txns = self.ask("show today's transactions").json
        self.assertGreaterEqual(txns["total"], 1)

    def test_permissions_manager_readonly_others_denied(self):
        self.assertEqual(self.ask("sales today", "manager").status_code, 200)
        self.assertEqual(self.ask("sales today", "kitchen").status_code, 403)
        self.assertEqual(self.ask("sales today", "cashier").status_code, 403)
        self.assertEqual(self.client.post(
            "/api/owner/ask", json={"query": "sales"}).status_code, 401)
        # Banner designer is owner-only.
        mgr = self.fresh("manager")
        self.assertEqual(mgr.post("/api/owner/banners/design/preview",
                                  json={"prompt": "20% off coffee"}).status_code, 403)
        self.assertEqual(self.client.post(
            "/api/owner/banners/design/preview",
            json={"prompt": "20% off coffee"}).status_code, 401)

    def test_mutation_and_sql_injection_refused_no_data_changed(self):
        conn = core.connect(self.db_path)
        before = conn.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
        conn.close()
        for q in ("delete all customers",
                  "DROP TABLE customers; show sales",
                  "update orders set total_paise=0",
                  "'; DELETE FROM reservations; --"):
            r = self.ask(q)
            self.assertEqual(r.status_code, 200, q)
            self.assertIn(r.json["intent"],
                          ("mutation_blocked", "help", "sales_summary",
                           "bookings"), q)
        conn = core.connect(self.db_path)
        after = conn.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
        conn.close()
        self.assertEqual(before, after)

    def test_pii_masking_and_owner_lookup(self):
        self.place_paid_order(phone="9811111111")
        txns = self.ask("show today's transactions").json
        phones = [r["phone"] for r in txns["rows"] if r.get("phone")]
        self.assertTrue(phones)
        self.assertTrue(all("9811111111" not in p for p in phones))
        self.assertTrue(all(p.endswith("1111") for p in phones))
        # Owner explicit lookup unmasks; manager lookup stays masked.
        own = self.ask("customer 9811111111 details").json
        self.assertEqual(own["intent"], "customer_lookup")
        self.assertEqual(own["rows"][0]["phone"], "9811111111")
        mgr = self.ask("customer 9811111111 details", "manager").json
        self.assertNotEqual(mgr["rows"][0]["phone"], "9811111111")
        self.assertNotIn("email", mgr["rows"][0])

    def test_pagination_limits_clamped(self):
        r = self.ask("bookings this month", limit=500, offset=0).json
        self.assertLessEqual(r["limit"], 100)
        self.assertLessEqual(len(r["rows"]), 100)

    def test_groq_classification_allowlist_and_fallback(self):
        conn = core.connect(self.db_path)
        order_svc.ensure_order_schema(conn)
        settings = {"groq_api_key": "test-key", "groq_model": "m",
                    "transport": groq_transport("sales_summary",
                                                limit=99999)}
        r = data_assistant.answer(conn, "kuch bhi ajeeb sa sawal",
                                  settings=settings)
        self.assertEqual(r["intent"], "sales_summary")
        self.assertEqual(r["provider"], "groq")
        # Non-allowlisted intent from model -> rules fallback.
        settings["transport"] = groq_transport("drop_everything")
        r = data_assistant.answer(conn, "aaj ki sales", settings=settings)
        self.assertEqual(r["intent"], "sales_summary")
        self.assertIn("fell back", r["provider"])
        # Provider error -> fallback, never raises, key never in output.
        def boom(url, payload, headers):
            raise ai_providers.ProviderError("down")
        settings["transport"] = boom
        r = data_assistant.answer(conn, "aaj ki sales", settings=settings)
        self.assertEqual(r["intent"], "sales_summary")
        self.assertNotIn("test-key", json.dumps(r))
        conn.close()


class TestBannerDesigner(AiBase):
    PROMPT = ("Diwali banner, deep green and gold, split layout, "
              "20% off desserts, headline: Diyas and coffee")

    def preview(self, client=None, **kw):
        client = client or self.fresh("owner")
        return client.post("/api/owner/banners/design/preview",
                           json={"prompt": self.PROMPT, **kw})

    def test_preview_publish_live_expire(self):
        owner = self.fresh("owner")
        r = self.preview(owner)
        self.assertEqual(r.status_code, 201, r.json)
        b = r.json
        self.assertEqual(b["status"], "draft")
        self.assertIn("pack-photo", b["provider"])
        self.assertIn("<svg", b["svg"])
        self.assertIsNone(self.client.get("/api/banner").json["banner"])
        # Coupon mandatory, owner-entered.
        bad = owner.post("/api/owner/banners/design/publish",
                         json={"template_id": b["id"], "coupon_code": ""})
        self.assertEqual(bad.status_code, 400)
        pub = owner.post("/api/owner/banners/design/publish",
                         json={"template_id": b["id"],
                               "coupon_code": "DIWALI20"})
        self.assertEqual(pub.status_code, 200, pub.json)
        live = self.client.get("/api/banner").json["banner"]
        self.assertEqual(live["coupon_code"], "DIWALI20")
        self.assertIn("DIWALI20", live["svg"])
        # Coupon actually redeems through the existing engine.
        conn = core.connect(self.db_path)
        self.assertTrue(core.redeem_coupon(conn, "DIWALI20",
                                           "9822222222")["redeemed"])
        # Auto-expire: move end date into the past, read reverts to none.
        conn.execute("UPDATE banner_templates SET ends_on=? WHERE id=?",
                     ((core.today() - timedelta(days=1)).isoformat(), b["id"]))
        conn.commit()
        conn.close()
        self.assertIsNone(self.client.get("/api/banner").json["banner"])

    def test_redemption_limits_per_customer_and_total(self):
        owner = self.fresh("owner")
        b = self.preview(owner, per_customer_limit=1,
                         total_redemption_limit=2).json
        owner.post("/api/owner/banners/design/publish",
                   json={"template_id": b["id"], "coupon_code": "LIMIT20"})
        conn = core.connect(self.db_path)
        core.redeem_coupon(conn, "LIMIT20", "9833333333")
        with self.assertRaises(core.RedemptionError):
            core.redeem_coupon(conn, "LIMIT20", "9833333333")  # per-customer
        core.redeem_coupon(conn, "LIMIT20", "9844444444")
        with self.assertRaises(core.RedemptionError):
            core.redeem_coupon(conn, "LIMIT20", "9855555555")  # total cap
        conn.close()

    def test_unpublish_and_rollback_version_history(self):
        owner = self.fresh("owner")
        b1 = self.preview(owner).json
        owner.post("/api/owner/banners/design/publish",
                   json={"template_id": b1["id"], "coupon_code": "FIRST20"})
        b2 = owner.post("/api/owner/banners/design/preview", json={
            "prompt": "Christmas banner centered layout 25% off hot chocolate "
                      "headline: Merry and warm"}).json
        owner.post("/api/owner/banners/design/publish",
                   json={"template_id": b2["id"], "coupon_code": "SECOND25"})
        self.assertEqual(
            self.client.get("/api/banner").json["banner"]["coupon_code"],
            "SECOND25")
        hist = owner.get("/api/owner/banners/design/history").json
        self.assertEqual(len(hist["banners"]), 2)
        # Unpublish v2 -> v1 (still in date range) becomes live again.
        owner.post(f"/api/owner/banners/design/{b2['id']}/unpublish")
        self.assertEqual(
            self.client.get("/api/banner").json["banner"]["coupon_code"],
            "FIRST20")
        # Rollback explicitly to v2 reuses its coupon.
        rb = owner.post(f"/api/owner/banners/design/{b2['id']}/rollback")
        self.assertEqual(rb.status_code, 200, rb.json)
        self.assertEqual(
            self.client.get("/api/banner").json["banner"]["coupon_code"],
            "SECOND25")

    def test_gemini_image_and_fallback_labelled(self):
        conn = core.connect(self.db_path)
        banner_designer.ensure_banner_schema(conn)
        settings = {"gemini_api_key": "test-key",
                    "gemini_image_model": "gemini-2.5-flash-image",
                    "transport": gemini_transport}
        b = banner_designer.design_preview(conn, self.PROMPT,
                                           settings=settings)
        b = banner_designer.wait_generation(conn, b["id"], timeout=5)
        self.assertEqual(b["image_kind"], "gemini")
        self.assertTrue(b["image_url"].startswith("data:image/png;base64,"))
        self.assertIn("Gemini", b["image_label"])
        self.assertNotIn("test-key", json.dumps(b))
        # Gemini failure -> pack photo fallback, labelled.
        def boom(url, payload, headers):
            raise ai_providers.ProviderError("down")
        settings["transport"] = boom
        b2 = banner_designer.design_preview(conn, self.PROMPT + " cozy",
                                            settings=settings)
        b2 = banner_designer.wait_generation(conn, b2["id"], timeout=5)
        self.assertEqual(b2["image_kind"], "pack_photo")
        self.assertIn("gemini-unavailable", b2["provider"])
        conn.close()

    def test_groq_copy_validated_no_invented_coupon(self):
        conn = core.connect(self.db_path)
        banner_designer.ensure_banner_schema(conn)
        settings = {"groq_api_key": "test-key", "groq_model": "m",
                    "transport": groq_transport(
                        "ignored", headline="Warm lights, warmer coffee",
                        subheadline="Desserts for slow evenings")}
        b = banner_designer.design_preview(conn, self.PROMPT,
                                           settings=settings)
        b = banner_designer.wait_generation(conn, b["id"], timeout=5)
        self.assertEqual(b["headline"], "Warm lights, warmer coffee")
        self.assertIn("groq-copy", b["provider"])
        self.assertIsNone(b["coupon_code"])  # still owner-only
        conn.close()

    def test_svg_escapes_owner_text(self):
        conn = core.connect(self.db_path)
        banner_designer.ensure_banner_schema(conn)
        b = banner_designer.design_preview(
            conn, '20% off coffee headline: <script>alert(1)</script> Sale')
        self.assertNotIn("<script>", b["svg"])
        self.assertIn("&lt;script&gt;", b["svg"])
        conn.close()

    def test_ai_status_never_exposes_keys(self):
        owner = self.fresh("owner")
        r = owner.get("/api/owner/ai/status")
        self.assertEqual(r.status_code, 200)
        self.assertIn("groq_configured", r.json)
        self.assertNotIn("api_key", json.dumps(r.json).lower())


class TestPerformance(AiBase):
    def test_instant_preview_then_async_enrichment_and_cache(self):
        conn = core.connect(self.db_path)
        banner_designer.ensure_banner_schema(conn)
        calls = {"n": 0}
        def slow_gemini(url, payload, headers):
            calls["n"] += 1
            time.sleep(0.4)
            return gemini_transport(url, payload, headers)
        settings = {"gemini_api_key": "test-key",
                    "gemini_image_model": "gemini-2.5-flash-image",
                    "transport": slow_gemini}
        started = time.perf_counter()
        b = banner_designer.design_preview(
            conn, TestBannerDesigner.PROMPT, settings=settings)
        instant_ms = (time.perf_counter() - started) * 1000
        self.assertLess(instant_ms, 350)  # did not wait for Gemini
        self.assertEqual(b["generation_status"], "pending")
        self.assertIn("timing_ms", b)
        done = banner_designer.wait_generation(conn, b["id"], timeout=5)
        self.assertEqual(done["generation_status"], "ready")
        self.assertEqual(done["image_kind"], "gemini")
        self.assertEqual(calls["n"], 1)
        # Identical prompt: cache reuse, zero new provider calls.
        b2 = banner_designer.design_preview(
            conn, TestBannerDesigner.PROMPT, settings=settings,
            async_enrich=False)
        self.assertEqual(calls["n"], 1)
        self.assertIn("cache", b2["provider"])
        conn.close()

    def test_gemini_image_compressed(self):
        from PIL import Image
        img = Image.new("RGB", (2400, 1350), (23, 69, 46))
        buf = io.BytesIO(); img.save(buf, "PNG")
        uri = ai_providers.compress_image_data_uri(
            "image/png", base64.b64encode(buf.getvalue()).decode())
        self.assertTrue(uri.startswith(("data:image/webp", "data:image/jpeg")))
        raw = base64.b64decode(uri.split(",", 1)[1])
        out = Image.open(io.BytesIO(raw))
        self.assertLessEqual(out.width, 1200)

    def test_data_assistant_cache_and_timing(self):
        conn = core.connect(self.db_path)
        order_svc.ensure_order_schema(conn)
        r1 = data_assistant.answer(conn, "aaj ki sales kitni hui?")
        self.assertIn("timing_ms", r1)
        self.assertFalse(r1["cache_hit"])
        r2 = data_assistant.answer(conn, "aaj ki sales kitni hui?")
        self.assertTrue(r2["cache_hit"])
        self.assertLess(r2["timing_ms"], 50)
        conn.close()

    def test_banner_svg_cached_static(self):
        owner = self.fresh("owner")
        b = owner.post("/api/owner/banners/design/preview", json={
            "prompt": TestBannerDesigner.PROMPT}).json
        owner.post("/api/owner/banners/design/publish",
                   json={"template_id": b["id"], "coupon_code": "CACHE20"})
        r = self.client.get(f"/api/banner/{b['id']}.svg")
        self.assertEqual(r.status_code, 200)
        self.assertIn("max-age=300", r.headers["Cache-Control"])
        etag = r.headers["ETag"]
        r2 = self.client.get(f"/api/banner/{b['id']}.svg",
                             headers={"If-None-Match": etag})
        self.assertEqual(r2.status_code, 304)
        self.assertEqual(self.client.get("/api/banner/99999.svg").status_code,
                         404)


class TestTwilioWhatsApp(AiBase):
    SETTINGS = {"twilio_account_sid": "ACtest", "twilio_auth_token": "test-token",
                "twilio_whatsapp_from": "whatsapp:+14155238886",
                "demo_recipients": ["9811111111"]}

    def test_twilio_send_allowlist_and_guard(self):
        conn = core.connect(self.db_path)
        calls = []
        def transport(url, form, token):
            calls.append((url, form))
            assert token == "test-token"
            return {"sid": "SM123", "status": "queued"}
        s = {**self.SETTINGS, "transport": transport}
        r = messaging.send_message(conn, "9811111111", "OTP 123456",
                                   settings=s, kind="otp",
                                   template_params=["123456"])
        self.assertEqual(r["status"], "sent")
        self.assertEqual(r["provider"], "twilio_whatsapp_sandbox")
        self.assertEqual(calls[0][1]["To"], "whatsapp:+919811111111")
        self.assertEqual(calls[0][1]["From"], "whatsapp:+14155238886")
        # Non-allowlisted: guarded, no provider call.
        r2 = messaging.send_message(conn, "9899999999", "hi", settings=s)
        self.assertEqual(r2["status"], "skipped_demo_guard")
        self.assertEqual(len(calls), 1)
        # No allowlist at all: also guarded (demo safety).
        s2 = {**self.SETTINGS, "demo_recipients": [], "transport": transport}
        self.assertEqual(messaging.send_message(
            conn, "9811111111", "hi", settings=s2)["status"],
            "skipped_demo_guard")
        # Status never exposes credentials.
        status = messaging.provider_status(s)
        self.assertTrue(status["twilio_configured"])
        self.assertNotIn("test-token", json.dumps(status))
        conn.close()

    def test_twilio_failure_and_mock_fallback(self):
        conn = core.connect(self.db_path)
        def boom(url, form, token):
            return {"error_code": 63016, "error_message": "outside window"}
        s = {**self.SETTINGS, "transport": boom}
        r = messaging.send_message(conn, "9811111111", "hi", settings=s)
        self.assertEqual(r["status"], "failed")
        self.assertIn("63016", r["detail"])
        # No creds -> mock fallback.
        r2 = messaging.send_message(conn, "9811111111", "hi", settings={})
        self.assertEqual(r2["status"], "mock_sent")
        conn.close()

    def test_twilio_content_sid_template_mode(self):
        # 21654: trial sender requires ContentSid; Body must be omitted.
        conn = core.connect(self.db_path)
        calls = []
        def transport(url, form, token):
            calls.append(form)
            return {"sid": "SM456", "status": "queued"}
        s = {**self.SETTINGS, "transport": transport,
             "twilio_content_sid": "HXtest123"}
        r = messaging.send_message(conn, "9811111111", "OTP 123456",
                                   settings=s, kind="otp")
        self.assertEqual(r["status"], "sent")
        self.assertEqual(calls[0]["ContentSid"], "HXtest123")
        self.assertEqual(json.loads(calls[0]["ContentVariables"]),
                         {"1": "OTP 123456"})
        self.assertNotIn("Body", calls[0])
        status = messaging.provider_status(s)
        self.assertTrue(status["twilio_content_template_configured"])
        self.assertNotIn("HXtest123", json.dumps(status))
        # Without ContentSid: Body-only, status flag False.
        s2 = {**self.SETTINGS, "transport": transport}
        messaging.send_message(conn, "9811111111", "hi", settings=s2)
        self.assertEqual(calls[1]["Body"], "hi")
        self.assertNotIn("ContentSid", calls[1])
        self.assertFalse(messaging.provider_status(s2)
                         ["twilio_content_template_configured"])
        # Env wiring.
        env = messaging.settings_from_config(
            {"TWILIO_CONTENT_SID": "HXenv"})
        self.assertEqual(env["twilio_content_sid"], "HXenv")
        conn.close()

    def test_booking_confirmation_message_logged(self):
        conn = core.connect(self.db_path)
        tomorrow = (core.today() + timedelta(days=1)).isoformat()
        # Same-day-free path is confirmed immediately; use today future slot
        # via tomorrow with deposit paid to avoid token hold.
        r = core.create_reservation(conn, "Guest", "9811111111", tomorrow,
                                    "19:00", 2, deposit_paid=True)
        rows = conn.execute(
            "SELECT body, status FROM message_log ORDER BY id DESC LIMIT 3"
        ).fetchall()
        self.assertTrue(any(r["confirmation_code"] in row["body"]
                            and "confirmed" in row["body"] for row in rows))
        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
