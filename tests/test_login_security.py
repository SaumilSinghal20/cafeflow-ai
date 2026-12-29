"""Staff login hardening: lockout, generic errors, audit, session
revocation/expiry, demo-password forced change, OTP lockout parity."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import login_security
import seed as seed_mod
from cafeflow import create_app


class LoginSecurityBase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        seed_mod.seed(self.db_path, customers=50, force=True).close()
        self.app = create_app({
            "DB_PATH": self.db_path, "TESTING": True,
            "SECRET_KEY": "test-secret",
            "RATE_STAFF_LOGIN_PER_HOUR": 1000,
            "RATE_AUTH_IP_PER_HOUR": 1000,
            "RATE_AUTH_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_VERIFY_PER_HOUR": 1000})
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def login(self, username, password, client=None):
        return (client or self.client).post(
            "/api/staff/login",
            json={"username": username, "password": password})


class TestLockout(LoginSecurityBase):
    def test_five_failures_lock_out_even_correct_password(self):
        for i in range(4):
            r = self.login("throwaway-user", "wrong-pass")
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.json["error"], "Invalid username or password.")
        r = self.login("throwaway-user", "wrong-pass")
        self.assertEqual(r.status_code, 429)
        self.assertIn("Try again in", r.json["error"])
        self.assertGreater(int(r.headers["Retry-After"]), 800)
        # Even the correct password for a real user locked by pair is 429
        # only for that username+IP; owner pair is unaffected.
        r = self.login("owner", "cafeflow-demo")
        self.assertEqual(r.status_code, 200)

    def test_generic_error_no_enumeration(self):
        unknown = self.login("no-such-user-xyz", "whatever1")
        wrong_pw = self.login("owner", "not-the-password")
        self.assertEqual(unknown.status_code, wrong_pw.status_code)
        self.assertEqual(unknown.json["error"], wrong_pw.json["error"])

    def test_success_resets_failures(self):
        for _ in range(4):
            self.assertEqual(self.login("manager", "bad").status_code, 401)
        self.assertEqual(self.login("manager", "manager-demo").status_code, 200)
        self.client.post("/api/staff/logout")
        for _ in range(4):  # counter restarted: still 401, not 429
            self.assertEqual(self.login("manager", "bad").status_code, 401)

    def test_exponential_backoff_unit(self):
        conn = core.connect(self.db_path)
        t0 = time.time()
        for _ in range(5):
            locked, retry = login_security.record_failure(
                conn, "victim", "1.2.3.4", now=t0)
        self.assertTrue(locked)
        self.assertTrue(890 < retry <= 901)
        # Second lockout after expiry doubles to ~30 min.
        t1 = t0 + 16 * 60
        for _ in range(5):
            locked, retry = login_security.record_failure(
                conn, "victim", "1.2.3.4", now=t1)
        self.assertTrue(locked)
        self.assertTrue(1790 < retry <= 1801)
        # Success resets escalation.
        login_security.record_success(conn, "victim", "1.2.3.4", now=t1)
        self.assertEqual(
            login_security.locked_retry_after(conn, "victim", "1.2.3.4",
                                              now=t1), 0)
        conn.close()

    def test_audit_and_alert_owner_only(self):
        for _ in range(5):
            self.login("probe-user", "bad")
        self.assertEqual(self.client.get("/api/owner/security").status_code, 401)
        kitchen = self.app.test_client()
        self.login("kitchen", "kitchen-demo", kitchen)
        self.assertEqual(kitchen.get("/api/owner/security").status_code, 403)
        owner = self.app.test_client()
        self.login("owner", "cafeflow-demo", owner)
        r = owner.get("/api/owner/security")
        self.assertEqual(r.status_code, 200)
        events = [e["event"] for e in r.json["recent"]]
        self.assertIn("lockout", events)
        self.assertIn("failure", events)
        self.assertIn("success", events)
        self.assertTrue(r.json["alert"])
        self.assertTrue(any(l["username"] == "probe-user"
                            for l in r.json["active_lockouts"]))


class TestSessions(LoginSecurityBase):
    def test_logout_revokes_server_side(self):
        c = self.app.test_client()
        self.login("owner", "cafeflow-demo", c)
        self.assertEqual(c.get("/api/staff/me").status_code, 200)
        # Capture cookie, logout, replay old cookie -> revoked.
        cookie = c.get_cookie("cafeflow_session")
        c.post("/api/staff/logout")
        replay = self.app.test_client()
        replay.set_cookie("cafeflow_session", cookie.value)
        self.assertEqual(replay.get("/api/staff/me").status_code, 401)

    def test_session_expiry(self):
        app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                          "SECRET_KEY": "test-secret",
                          "STAFF_SESSION_HOURS": 0,
                          "RATE_STAFF_LOGIN_PER_HOUR": 1000})
        c = app.test_client()
        r = c.post("/api/staff/login",
                   json={"username": "owner", "password": "cafeflow-demo"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/staff/me").status_code, 401)


class TestDemoPasswordForcedChange(LoginSecurityBase):
    def test_production_demo_password_blocks_until_changed(self):
        app = create_app({"DB_PATH": self.db_path, "TESTING": True,
                          "SECRET_KEY": "test-secret", "DEMO_MODE": False,
                          "RATE_STAFF_LOGIN_PER_HOUR": 1000})
        c = app.test_client()
        r = c.post("/api/staff/login",
                   json={"username": "owner", "password": "cafeflow-demo"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json["must_change_password"])
        self.assertEqual(c.get("/api/owner/metrics").status_code, 403)
        self.assertEqual(c.get("/api/staff/me").status_code, 200)
        r = c.post("/api/staff/change-password", json={
            "current_password": "cafeflow-demo",
            "new_password": "a-strong-new-pass-1"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(c.get("/api/owner/metrics").status_code, 200)
        # Old demo password no longer works.
        c2 = app.test_client()
        self.assertEqual(c2.post("/api/staff/login", json={
            "username": "owner", "password": "cafeflow-demo"}).status_code, 401)


class TestOtpLockout(LoginSecurityBase):
    def test_wrong_otp_lockout_blocks_request_and_verify(self):
        phone = "9876543210"
        r = self.client.post("/api/auth/customer/request-code",
                             json={"phone": phone})
        self.assertEqual(r.status_code, 200)
        code = r.json["demo_code"]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            self.assertEqual(self.client.post(
                "/api/auth/customer/verify",
                json={"phone": phone, "code": wrong}).status_code, 400)
        r = self.client.post("/api/auth/customer/verify",
                             json={"phone": phone, "code": wrong})
        self.assertEqual(r.status_code, 429)
        # Correct code and fresh-code request both blocked while locked.
        self.assertEqual(self.client.post(
            "/api/auth/customer/verify",
            json={"phone": phone, "code": code}).status_code, 429)
        self.assertEqual(self.client.post(
            "/api/auth/customer/request-code",
            json={"phone": phone}).status_code, 429)


if __name__ == "__main__":
    unittest.main()


class TestAggregateLockout(LoginSecurityBase):
    def test_ip_rotation_still_locks_username(self):
        # Behind one trusted proxy (Render): proxy appends real client IP
        # as last XFF entry; rotating real IPs still hit aggregate cap.
        self.app.config["TRUSTED_PROXY_HOPS"] = 1
        codes = []
        for i in range(15):
            r = self.client.post(
                "/api/staff/login",
                json={"username": "rotating-probe", "password": "bad"},
                headers={"X-Forwarded-For": f"1.2.3.4, 10.0.0.{i}"})
            codes.append(r.status_code)
        self.assertEqual(codes[:14], [401] * 14)
        self.assertEqual(codes[14], 429)
