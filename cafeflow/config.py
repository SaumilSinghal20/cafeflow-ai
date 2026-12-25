"""Config from environment (12-factor). Demo defaults let the free demo
boot with zero setup; production MUST set SECRET_KEY and owner credentials."""
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Config:
    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "cafeflow-demo-secret-change-me-in-production")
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
    DEMO_MODE = os.environ.get("CAFEFLOW_DEMO_MODE", "1") == "1"
    MAX_CONTENT_LENGTH = 64 * 1024
    RATE_RES_IP_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_RES_IP", "10"))
    RATE_RES_PHONE_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_RES_PHONE", "5"))
    RATE_AUTH_IP_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_IP", "10"))
    RATE_AUTH_PHONE_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_PHONE", "5"))
    RATE_AUTH_VERIFY_PER_HOUR = int(os.environ.get("CAFEFLOW_RATE_AUTH_VERIFY", "30"))
