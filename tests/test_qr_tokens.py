"""Stable table QR tokens across demo DB reseeds/deploys.

Regression: random per-seed tokens made every previously opened/printed
table link fail after a Render deploy reseeded SQLite.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core
import orders as order_svc
import seed as seed_mod
from cafeflow import create_app


class StableQrTokenTests(unittest.TestCase):
    def make_db(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        conn = seed_mod.seed(path, customers=30, force=True)
        conn.close()
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def make_app(self, db_path, **overrides):
        config = {
            "DB_PATH": db_path,
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "RATE_RES_IP_PER_HOUR": 1000,
            "RATE_RES_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_IP_PER_HOUR": 1000,
            "RATE_AUTH_PHONE_PER_HOUR": 1000,
            "RATE_AUTH_VERIFY_PER_HOUR": 1000,
        }
        config.update(overrides)
        return create_app(config)

    def demo_token(self, client, label="B1"):
        response = client.get("/api/order/demo-tables")
        self.assertEqual(response.status_code, 200, response.json)
        return next(t for t in response.json["tables"]
                    if t["label"] == label)

    def test_token_stable_across_two_fresh_reseeds(self):
        first = self.demo_token(self.make_app(self.make_db()).test_client())
        second = self.demo_token(self.make_app(self.make_db()).test_client())

        self.assertEqual(first["qr_token"], second["qr_token"])
        self.assertEqual(first["qr_path"], second["qr_path"])
        self.assertEqual(
            first["qr_token"], order_svc.table_qr_token("B1"))

    def test_existing_random_token_migrates_to_stable_token(self):
        db_path = self.make_db()
        client = self.make_app(db_path).test_client()
        stable = self.demo_token(client)["qr_token"]

        conn = core.connect(db_path)
        conn.execute(
            "UPDATE cafe_tables SET qr_token = ? WHERE label = 'B1'",
            ("old-random-token-from-before-fix",))
        conn.commit()
        conn.close()

        # App startup is the deploy/restart path.
        client = self.make_app(db_path).test_client()
        self.assertEqual(self.demo_token(client)["qr_token"], stable)

    def test_wrong_token_rejected_with_demo_recovery(self):
        client = self.make_app(self.make_db()).test_client()
        response = client.post("/api/order/session", json={
            "table_label": "B1",
            "token": "stale-token-from-old-deploy",
            "name": "Test Guest",
            "phone": "9811111111",
        })

        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json["invalid_table_qr"])
        self.assertTrue(response.json["demo_mode"])
        self.assertEqual(response.json["recovery"], "pick_demo_table")
        self.assertIn("Pick a demo table",
                      response.json["recovery_message"])

    def test_demo_recovery_endpoint_returns_working_fresh_link(self):
        client = self.make_app(self.make_db()).test_client()
        table = self.demo_token(client, "B1")
        self.assertEqual(
            table["qr_path"],
            f"/order?table=B1&token={table['qr_token']}")

        response = client.post("/api/order/session", json={
            "table_label": "B1",
            "token": table["qr_token"],
            "name": "Test Guest",
            "phone": "9811111111",
            "consent": True,
        })
        self.assertEqual(response.status_code, 201, response.json)
        self.assertEqual(response.json["table_label"], "B1")
        self.assertEqual(client.get("/api/order/menu").status_code, 200)

    def test_production_wrong_token_asks_staff_and_hides_picker(self):
        client = self.make_app(
            self.make_db(), DEMO_MODE=False).test_client()

        self.assertEqual(
            client.get("/api/order/demo-tables").status_code, 404)
        response = client.post("/api/order/session", json={
            "table_label": "B1",
            "token": "wrong",
            "name": "Test Guest",
            "phone": "9811111111",
        })
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json["invalid_table_qr"])
        self.assertFalse(response.json["demo_mode"])
        self.assertEqual(response.json["recovery"], "ask_staff")
        self.assertIn("ask staff", response.json["recovery_message"])

    def test_secret_rotation_intentionally_invalidates_old_qr(self):
        db_path = self.make_db()
        old_token = self.demo_token(
            self.make_app(db_path, QR_SECRET="old-secret").test_client()
        )["qr_token"]

        rotated = self.make_app(
            db_path, QR_SECRET="rotated-secret").test_client()
        new_token = self.demo_token(rotated)["qr_token"]
        self.assertNotEqual(old_token, new_token)

        rejected = rotated.post("/api/order/session", json={
            "table_label": "B1",
            "token": old_token,
            "name": "Test Guest",
            "phone": "9811111111",
        })
        self.assertEqual(rejected.status_code, 400)
        accepted = rotated.post("/api/order/session", json={
            "table_label": "B1",
            "token": new_token,
            "name": "Test Guest",
            "phone": "9811111111",
        })
        self.assertEqual(accepted.status_code, 201, accepted.json)


if __name__ == "__main__":
    unittest.main()
