"""CafeFlow AI demo server — Python stdlib only, no dependencies, no API keys.

Run:  python3 app.py [--port 8000]
Demo owner login (local demo only): owner / cafeflow-demo
"""
import argparse
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import core
import seed as seed_mod

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "data", "cafeflow.db")
STATIC = os.path.join(BASE, "static")

OWNER_USERNAME = os.environ.get("CAFEFLOW_OWNER_USER", "owner")
OWNER_PASSWORD = os.environ.get("CAFEFLOW_OWNER_PASSWORD", "cafeflow-demo")  # demo only
SESSIONS = set()

CONTENT_TYPES = {".html": "text/html", ".css": "text/css", ".js": "application/javascript",
                 ".webp": "image/webp", ".png": "image/png",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml"}


def db():
    return core.connect(DB_PATH)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

    # ------------------------------------------------------------- helpers
    def send_json(self, obj, status=200, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return {}

    def is_owner(self):
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("cafeflow_session="):
                return part.split("=", 1)[1] in SESSIONS
        return False

    def require_owner(self):
        if not self.is_owner():
            self.send_json({"error": "Owner login required."}, 401)
            return False
        return True

    # ----------------------------------------------------------------- GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)
        conn = db()
        try:
            if path == "/api/health":
                n = conn.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
                return self.send_json({"ok": True, "customers": n, "demo": True})
            if path == "/api/cafe":
                return self.send_json({"cafe": core.CAFE_INFO, "menu": core.MENU,
                                       "offers": core.list_public_offers(conn),
                                       "time_slots": core.TIME_SLOTS})
            if path == "/api/offers":
                return self.send_json({"offers": core.list_public_offers(conn)})
            if path == "/api/availability":
                d = (qs.get("date") or [core.today().isoformat()])[0]
                return self.send_json({"date": d, "slots": core.slot_availability(conn, d)})
            if path.startswith("/api/owner/"):
                if not self.require_owner():
                    return
                if path == "/api/owner/metrics":
                    return self.send_json(core.owner_metrics(conn))
                if path == "/api/owner/reservations":
                    return self.send_json({"reservations": core.recent_reservations(conn, 50)})
                if path == "/api/owner/feedback":
                    return self.send_json({"feedback": core.recent_feedback(conn, 50)})
                if path == "/api/owner/inactive":
                    days = int((qs.get("days") or ["45"])[0])
                    limit = int((qs.get("limit") or ["50"])[0])
                    return self.send_json(core.inactive_customers(conn, days, limit=limit))
                if path == "/api/owner/messages":
                    rows = conn.execute(
                        "SELECT * FROM message_log ORDER BY id DESC LIMIT 50").fetchall()
                    return self.send_json({"messages": [dict(r) for r in rows],
                                           "note": "Mock WhatsApp log — nothing was really sent."})
                return self.send_json({"error": "Not found"}, 404)
            return self.serve_static(path)
        finally:
            conn.close()

    def serve_static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        full = os.path.normpath(os.path.join(STATIC, path.lstrip("/")))
        if not full.startswith(STATIC) or not os.path.isfile(full):
            return self.send_json({"error": "Not found"}, 404)
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------------------------------------------------------------- POST
    def do_POST(self):
        path = urlparse(self.path).path
        data = self.read_json()
        conn = db()
        try:
            if path == "/api/reservations":
                try:
                    r = core.create_reservation(conn, data.get("name"), data.get("phone"),
                                                data.get("date"), data.get("time"),
                                                data.get("party_size"))
                    return self.send_json(r, 201)
                except core.SlotFullError as e:
                    return self.send_json({"error": str(e)}, 409)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)

            if path == "/api/feedback":
                try:
                    r = core.add_feedback(conn, data.get("name"), data.get("phone"),
                                          data.get("rating"), data.get("comment"))
                    return self.send_json(r, 201)
                except (ValueError, TypeError) as e:
                    return self.send_json({"error": str(e)}, 400)

            if path == "/api/chat":
                return self.send_json({"reply": core.chat_reply(conn, data.get("message"))})

            if path == "/api/redeem":
                try:
                    r = core.redeem_coupon(conn, data.get("coupon_code"), data.get("phone"))
                    return self.send_json(r)
                except core.RedemptionError as e:
                    return self.send_json({"error": str(e)}, 400)

            if path == "/api/owner/login":
                if (data.get("username") == OWNER_USERNAME
                        and data.get("password") == OWNER_PASSWORD):
                    token = secrets.token_hex(16)
                    SESSIONS.add(token)
                    return self.send_json(
                        {"ok": True},
                        headers={"Set-Cookie": f"cafeflow_session={token}; Path=/; HttpOnly"})
                return self.send_json({"error": "Invalid demo credentials."}, 401)

            if path.startswith("/api/owner/"):
                if not self.require_owner():
                    return
                if path == "/api/owner/ask":
                    try:
                        return self.send_json(core.answer_owner_query(conn, data.get("query")))
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                if path == "/api/owner/banners/parse":
                    try:
                        return self.send_json(core.parse_offer_prompt(data.get("prompt")))
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                if path == "/api/owner/banners/publish":
                    try:
                        r = core.publish_banner_offer(
                            conn, data.get("prompt"), data.get("coupon_code"),
                            data.get("per_customer_limit", 1))
                        return self.send_json(r, 201)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                if path == "/api/owner/campaigns":
                    try:
                        r = core.create_inactive_campaign(
                            conn, data.get("name") or "We miss you",
                            data.get("inactive_days", 45), data.get("coupon_code"),
                            data.get("discount_percent", 20), data.get("valid_days", 14),
                            data.get("max_recipients", 500))
                        return self.send_json(r, 201)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, 400)
                return self.send_json({"error": "Not found"}, 404)

            return self.send_json({"error": "Not found"}, 404)
        finally:
            conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    if not os.path.exists(DB_PATH):
        print("No database found — seeding 10,000 synthetic customers...")
        seed_mod.seed(DB_PATH, customers=10000)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"CafeFlow AI demo running at http://127.0.0.1:{args.port}")
    print("Owner demo login: owner / cafeflow-demo")
    server.serve_forever()


if __name__ == "__main__":
    main()
