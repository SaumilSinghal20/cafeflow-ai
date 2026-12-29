"""Config from environment (12-factor). Demo defaults let the free demo
boot with zero setup; production MUST set SECRET_KEY and owner credentials."""
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _is_render():
    return bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))


def _demo_default():
    # Explicit env wins. On Render/production demo is OFF by default; the
    # public demo service opts in with CAFEFLOW_DEMO_MODE=1 (render.yaml).
    # Local dev keeps zero-setup demo.
    v = os.environ.get("CAFEFLOW_DEMO_MODE")
    if v is not None:
        return v == "1"
    if _is_render() or os.environ.get("CAFEFLOW_ENV") == "production":
        return False
    return True


DEMO_SECRET_KEY = "cafeflow-demo-secret-change-me-in-production"


class Config:
    # Public fallback is LOCAL DEMO ONLY. create_app replaces it with a
    # generated per-instance secret on Render/production (fail closed:
    # cookies forged with the public value are rejected). Set SECRET_KEY
    # in the host env for stable sessions across restarts/instances.
    SECRET_KEY = os.environ.get("SECRET_KEY", DEMO_SECRET_KEY)
    IS_RENDER = _is_render()
    SESSION_COOKIE_NAME = "cafeflow_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30  # customer sign-in: 30 days
    DB_PATH = os.environ.get(
        "CAFEFLOW_DB_PATH", os.path.join(BASE, "data", "cafeflow.db"))
    SEED_CUSTOMERS = int(os.environ.get("CAFEFLOW_SEED_CUSTOMERS", "10000"))
    OWNER_USERNAME = os.environ.get("CAFEFLOW_OWNER_USER", "owner")
    # Demo password (fictional cafe, documented). Prefer
    # CAFEFLOW_OWNER_PASSWORD_HASH (werkzeug hash) in production.
    OWNER_PASSWORD = os.environ.get("CAFEFLOW_OWNER_PASSWORD", "cafeflow-demo")
    OWNER_PASSWORD_HASH = os.environ.get("CAFEFLOW_OWNER_PASSWORD_HASH", "")
    GST_RATE = float(os.environ.get("CAFEFLOW_GST_RATE", "0.05"))
    # Anti-prank policy (see FLASK_BACKEND.md)
    RESERVATION_HOLD_MINUTES = int(os.environ.get("CAFEFLOW_HOLD_MINUTES", "10"))
    FREE_PARTY_CAP = int(os.environ.get("CAFEFLOW_FREE_PARTY_CAP", "6"))
    WALKIN_BUFFER_FRACTION = float(os.environ.get("CAFEFLOW_WALKIN_BUFFER", "0.20"))
    # Peak deposit rule (weekend evening, 5+ guests): off in demo so the
    # public flow stays frictionless; turn on for a real cafe.
    PEAK_DEPOSIT_ENABLED = os.environ.get("CAFEFLOW_PEAK_DEPOSIT", "0") == "1"
    # Demo mode exposes GET /api/order/demo-tables (table tokens for the
    # no-QR demo picker). MUST be 0 for a real cafe — tokens only via QR print.
    DEMO_MODE = _demo_default()
    # Trusted reverse-proxy hops for X-Forwarded-For. Render's edge appends
    # the real client IP, so with 1 hop the LAST entry is trustworthy and
    # a spoofed prefix is ignored. Locally 0 = header ignored entirely.
    TRUSTED_PROXY_HOPS = int(os.environ.get(
        "CAFEFLOW_TRUSTED_PROXY_HOPS", "1" if _is_render() else "0"))
    # Stable printed table-QR tokens are HMACs of the table label with this
    # secret, so they survive DB reseeds/deploys. Demo default is public and
    # labelled; production MUST set a long random CAFEFLOW_QR_SECRET.
    # Rotating it intentionally invalidates all previously printed QR codes.
    QR_SECRET = os.environ.get(
        "CAFEFLOW_QR_SECRET",
        "cafeflow-demo-qr-secret-change-me-in-production")
    MAX_CONTENT_LENGTH = 64 * 1024
    RATE_RES_IP_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_RES_IP", "10"))
    RATE_RES_PHONE_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_RES_PHONE", "5"))
    RATE_AUTH_IP_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_IP", "10"))
    RATE_AUTH_PHONE_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_PHONE", "5"))
    RATE_AUTH_VERIFY_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_VERIFY", "30"))
    RATE_STAFF_LOGIN_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_STAFF_LOGIN", "20"))
    # Staff login hardening: DB-backed lockout per username+IP (see
    # login_security.py) + server-side session expiry/revocation.
    LOGIN_MAX_FAILURES = int(os.environ.get("CAFEFLOW_LOGIN_MAX_FAILURES", "5"))
    LOGIN_WINDOW_MINUTES = int(os.environ.get("CAFEFLOW_LOGIN_WINDOW_MINUTES", "15"))
    LOGIN_LOCKOUT_MINUTES = int(os.environ.get("CAFEFLOW_LOGIN_LOCKOUT_MINUTES", "15"))
    # Aggregate per-username cap across IPs (IP-rotation defence).
    LOGIN_USERNAME_MAX_FAILURES = int(
        os.environ.get("CAFEFLOW_LOGIN_USERNAME_MAX_FAILURES", "15"))
    STAFF_SESSION_HOURS = float(os.environ.get("CAFEFLOW_STAFF_SESSION_HOURS", "12"))
    # Set CAFEFLOW_COOKIE_SECURE=1 behind HTTPS in production.
    SESSION_COOKIE_SECURE = os.environ.get("CAFEFLOW_COOKIE_SECURE", "0") == "1"
    DEMO_DEFAULT_PASSWORDS = {"cafeflow-demo", "manager-demo",
                              "kitchen-demo", "cashier-demo"}
    # Staff roles (B4): demo users seeded with documented demo passwords,
    # each env-overridable. Real cafe: change in /admin + DEMO_MODE=0.
    STAFF_DEMO_USERS = [
        (os.environ.get("CAFEFLOW_OWNER_USER", "owner"),
         os.environ.get("CAFEFLOW_OWNER_PASSWORD", "cafeflow-demo"), "owner"),
        (os.environ.get("CAFEFLOW_MANAGER_USER", "manager"),
         os.environ.get("CAFEFLOW_MANAGER_PASSWORD", "manager-demo"), "manager"),
        (os.environ.get("CAFEFLOW_KITCHEN_USER", "kitchen"),
         os.environ.get("CAFEFLOW_KITCHEN_PASSWORD", "kitchen-demo"), "kitchen"),
        (os.environ.get("CAFEFLOW_CASHIER_USER", "cashier"),
         os.environ.get("CAFEFLOW_CASHIER_PASSWORD", "cashier-demo"), "cashier"),
    ]
    # Razorpay (B4): env-gated, test-mode keys only via Render env.
    # Absent keys -> labelled mock payment flow, demo works with zero env.
    RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
    RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    RAZORPAY_TRANSPORT = None  # injectable in tests only
    # WhatsApp Cloud API (B4): env-gated; absent -> mock message log.
    WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v21.0")
    # Demo integration (WHATSAPP_DEMO.md): template OTP/offers + demo guard.
    WHATSAPP_OTP_TEMPLATE = os.environ.get("WHATSAPP_OTP_TEMPLATE", "cafeflow_otp")
    WHATSAPP_OTP_LANGUAGE = os.environ.get("WHATSAPP_OTP_LANGUAGE", "en")
    WHATSAPP_OTP_BUTTON = os.environ.get("WHATSAPP_OTP_BUTTON", "0")
    WHATSAPP_OFFER_TEMPLATE = os.environ.get("WHATSAPP_OFFER_TEMPLATE", "")
    WHATSAPP_OFFER_LANGUAGE = os.environ.get("WHATSAPP_OFFER_LANGUAGE", "en")
    WHATSAPP_DEMO_TEXT = os.environ.get("WHATSAPP_DEMO_TEXT", "0")
    WHATSAPP_DEMO_RECIPIENTS = os.environ.get("WHATSAPP_DEMO_RECIPIENTS", "")
    WHATSAPP_TRANSPORT = None  # injectable in tests only
    # Twilio WhatsApp Sandbox (free demo, no Facebook): env-gated,
    # server-side only. Recipients must join sandbox + be allowlisted.
    WHATSAPP_PROVIDER = os.environ.get("WHATSAPP_PROVIDER", "")
    TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
    TWILIO_WHATSAPP_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "")
    TWILIO_DEMO_RECIPIENTS = os.environ.get("TWILIO_DEMO_RECIPIENTS", "")
    TWILIO_CONTENT_SID = os.environ.get("TWILIO_CONTENT_SID", "")
    # AI providers (owner data assistant + banner designer): env-gated,
    # server-side only, never sent to browser. Absent -> rule-based /
    # theme-pack fallback, clearly labelled in admin.
    GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
    GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    GEMINI_IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL",
                                        "gemini-2.5-flash-image")
    AI_TRANSPORT = None  # injectable in tests only
