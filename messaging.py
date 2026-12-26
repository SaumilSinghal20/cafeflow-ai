"""WhatsApp messaging abstraction (Phase B4).

One interface, two providers:
- MockProvider (default, demo): writes message_log rows only. Nothing
  leaves the machine. This is what runs with zero env vars.
- WhatsAppCloudProvider: Meta WhatsApp Cloud API skeleton, used ONLY when
  WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID are set in the environment.
  Without those env vars it is never constructed/called.

OTP codes, reservation confirmations and campaigns all route through
send_message() so swapping mock -> real is a config change, not a rewrite.
"""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

CAFE_TZ = ZoneInfo("Asia/Kolkata")


def _now():
    return datetime.now(CAFE_TZ).replace(tzinfo=None).isoformat(timespec="seconds")


def settings_from_config(config):
    """Pull messaging settings out of Flask config (or a plain dict)."""
    get = config.get if hasattr(config, "get") else lambda k, d=None: d
    return {
        "token": get("WHATSAPP_TOKEN", "") or "",
        "phone_number_id": get("WHATSAPP_PHONE_NUMBER_ID", "") or "",
        "api_version": get("WHATSAPP_API_VERSION", "v21.0") or "v21.0",
    }


def settings_from_env():
    return {
        "token": os.environ.get("WHATSAPP_TOKEN", ""),
        "phone_number_id": os.environ.get("WHATSAPP_PHONE_NUMBER_ID", ""),
        "api_version": os.environ.get("WHATSAPP_API_VERSION", "v21.0"),
    }


class MockProvider:
    """Demo provider: log rows only, clearly labelled mock_sent."""
    name = "whatsapp_mock"
    channel = "whatsapp_mock"

    def send_text(self, conn, phone, body, customer_id=None, campaign_id=None):
        conn.execute(
            """INSERT INTO message_log
               (campaign_id, customer_id, channel, body, status, created_at)
               VALUES (?, ?, 'whatsapp_mock', ?, 'mock_sent', ?)""",
            (campaign_id, customer_id, f"[MOCK WhatsApp] {body}", _now()))
        return {"provider": self.name, "status": "mock_sent", "phone": phone}

    def send_template(self, conn, phone, template, params=None,
                      customer_id=None, campaign_id=None):
        body = f"Template '{template}' params={params or []}"
        return self.send_text(conn, phone, body, customer_id, campaign_id)


class WhatsAppCloudProvider:
    """Meta WhatsApp Cloud API. Env-gated: only constructed when a token
    and phone-number-id are configured. Template messages are the correct
    production path for OTP/marketing (24h window rules); send_text works
    inside an open customer-service window."""
    name = "whatsapp_cloud"
    channel = "whatsapp"

    def __init__(self, token, phone_number_id, api_version="v21.0",
                 transport=None):
        if not token or not phone_number_id:
            raise ValueError(
                "WhatsAppCloudProvider requires WHATSAPP_TOKEN and "
                "WHATSAPP_PHONE_NUMBER_ID env vars.")
        self.token = token
        self.phone_number_id = phone_number_id
        self.api_version = api_version
        self._transport = transport  # injectable for tests

    def _post(self, payload):
        url = (f"https://graph.facebook.com/{self.api_version}/"
               f"{self.phone_number_id}/messages")
        if self._transport is not None:
            return self._transport(url, payload, self.token)
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())

    @staticmethod
    def _wa_id(phone):
        digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
        return digits if len(digits) > 10 else "91" + digits

    def send_text(self, conn, phone, body, customer_id=None, campaign_id=None):
        return self._send(conn, phone, {
            "messaging_product": "whatsapp", "to": self._wa_id(phone),
            "type": "text", "text": {"body": body}},
            body, customer_id, campaign_id)

    def send_template(self, conn, phone, template, params=None,
                      customer_id=None, campaign_id=None, language="en"):
        components = []
        if params:
            components.append({
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in params]})
        return self._send(conn, phone, {
            "messaging_product": "whatsapp", "to": self._wa_id(phone),
            "type": "template",
            "template": {"name": template, "language": {"code": language},
                         "components": components}},
            f"Template '{template}' params={params or []}",
            customer_id, campaign_id)

    def _send(self, conn, phone, payload, log_body, customer_id, campaign_id):
        try:
            resp = self._post(payload)
            status = "sent"
            detail = (resp.get("messages") or [{}])[0].get("id", "")
        except Exception as e:  # network/API failure: log, never crash caller
            status, detail = "failed", str(e)[:200]
        conn.execute(
            """INSERT INTO message_log
               (campaign_id, customer_id, channel, body, status, created_at)
               VALUES (?, ?, 'whatsapp', ?, ?, ?)""",
            (campaign_id, customer_id, log_body, status, _now()))
        return {"provider": self.name, "status": status, "phone": phone,
                "detail": detail}


def get_provider(settings=None):
    """Cloud provider only when fully configured; mock otherwise."""
    s = settings or settings_from_env()
    if s.get("token") and s.get("phone_number_id"):
        return WhatsAppCloudProvider(
            s["token"], s["phone_number_id"], s.get("api_version", "v21.0"))
    return MockProvider()


def send_message(conn, phone, body, customer_id=None, campaign_id=None,
                 settings=None, template=None, template_params=None):
    """Single entry point for OTP / confirmations / campaigns."""
    provider = get_provider(settings)
    if template and isinstance(provider, WhatsAppCloudProvider):
        return provider.send_template(
            conn, phone, template, template_params,
            customer_id=customer_id, campaign_id=campaign_id)
    return provider.send_text(conn, phone, body, customer_id=customer_id,
                              campaign_id=campaign_id)
