"""WhatsApp messaging abstraction (B4 + demo integration).

MockProvider (default): message_log rows only, nothing leaves machine.
WhatsAppCloudProvider: Meta Cloud API, only when WHATSAPP_TOKEN +
WHATSAPP_PHONE_NUMBER_ID set. Meta test number = free, up to 5 verified
recipients — see WHATSAPP_DEMO.md.

WHATSAPP_DEMO_RECIPIENTS restricts cloud sends to those numbers; others
logged `skipped_demo_guard`. OTP uses authentication template
WHATSAPP_OTP_TEMPLATE (default cafeflow_otp), text fallback when
WHATSAPP_DEMO_TEXT=1 and template fails. Campaigns use
WHATSAPP_OFFER_TEMPLATE when set. Meta errors parsed into
message_log.detail; token never logged.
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


def normalize_wa_id(phone):
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return "91" + digits if len(digits) == 10 else digits


def _parse_recipients(raw):
    items = raw if isinstance(raw, (list, tuple, set)) else str(raw or "").split(",")
    return [normalize_wa_id(x) for x in items if str(x).strip()]


def _truthy(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def settings_from_config(config):
    get = config.get if hasattr(config, "get") else lambda k, d=None: d
    return {
        "token": get("WHATSAPP_TOKEN", "") or "",
        "phone_number_id": get("WHATSAPP_PHONE_NUMBER_ID", "") or "",
        "api_version": get("WHATSAPP_API_VERSION", "v21.0") or "v21.0",
        "otp_template": get("WHATSAPP_OTP_TEMPLATE", "cafeflow_otp") or "cafeflow_otp",
        "otp_language": get("WHATSAPP_OTP_LANGUAGE", "en") or "en",
        "otp_button": _truthy(get("WHATSAPP_OTP_BUTTON", "0")),
        "offer_template": get("WHATSAPP_OFFER_TEMPLATE", "") or "",
        "offer_language": get("WHATSAPP_OFFER_LANGUAGE", "en") or "en",
        "demo_text": _truthy(get("WHATSAPP_DEMO_TEXT", "0")),
        "demo_recipients": _parse_recipients(get("WHATSAPP_DEMO_RECIPIENTS", "")),
        "transport": get("WHATSAPP_TRANSPORT", None),
    }


def settings_from_env():
    return settings_from_config(os.environ)


def _log(conn, campaign_id, customer_id, channel, body, status, detail=""):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(message_log)")]
    if "detail" in cols:
        conn.execute(
            "INSERT INTO message_log (campaign_id, customer_id, channel, body,"
            " status, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (campaign_id, customer_id, channel, body, status, detail, _now()))
    else:
        conn.execute(
            "INSERT INTO message_log (campaign_id, customer_id, channel, body,"
            " status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (campaign_id, customer_id, channel, body, status, _now()))


class MockProvider:
    name = "whatsapp_mock"
    channel = "whatsapp_mock"

    def send_text(self, conn, phone, body, customer_id=None, campaign_id=None):
        _log(conn, campaign_id, customer_id, "whatsapp_mock",
             f"[MOCK WhatsApp] {body}", "mock_sent")
        return {"provider": self.name, "status": "mock_sent", "phone": phone}

    def send_template(self, conn, phone, template, params=None,
                      customer_id=None, campaign_id=None, **kw):
        return self.send_text(
            conn, phone, f"Template '{template}' params={params or []}",
            customer_id, campaign_id)


def parse_meta_error(exc):
    """Meta error code/message only — never the token."""
    body = None
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = json.loads(exc.read().decode())
        except Exception:
            body = None
    elif isinstance(exc, dict):
        body = exc
    if isinstance(body, dict) and body.get("error"):
        err = body["error"]
        detail = f"Meta error {err.get('code', '')}"
        if err.get("error_subcode"):
            detail += f"/{err['error_subcode']}"
        return f"{detail}: {err.get('message', '')}"[:300]
    return str(exc)[:300]


class WhatsAppCloudProvider:
    name = "whatsapp_cloud"
    channel = "whatsapp"

    def __init__(self, token, phone_number_id, api_version="v21.0",
                 transport=None, demo_recipients=None):
        if not token or not phone_number_id:
            raise ValueError(
                "WhatsAppCloudProvider requires WHATSAPP_TOKEN and "
                "WHATSAPP_PHONE_NUMBER_ID env vars.")
        self.token = token
        self.phone_number_id = phone_number_id
        self.api_version = api_version
        self._transport = transport
        self.demo_recipients = _parse_recipients(demo_recipients or [])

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
        return normalize_wa_id(phone)

    def _guarded(self, conn, phone, log_body, customer_id, campaign_id):
        if self.demo_recipients and self._wa_id(phone) not in self.demo_recipients:
            detail = ("Demo guard: number not in WHATSAPP_DEMO_RECIPIENTS, "
                      "real send skipped.")
            _log(conn, campaign_id, customer_id, "whatsapp", log_body,
                 "skipped_demo_guard", detail)
            return {"provider": self.name, "status": "skipped_demo_guard",
                    "phone": phone, "detail": detail}
        return None

    def send_text(self, conn, phone, body, customer_id=None, campaign_id=None):
        blocked = self._guarded(conn, phone, body, customer_id, campaign_id)
        if blocked:
            return blocked
        return self._send(conn, phone, {
            "messaging_product": "whatsapp", "to": self._wa_id(phone),
            "type": "text", "text": {"body": body}},
            body, customer_id, campaign_id)

    def send_template(self, conn, phone, template, params=None,
                      customer_id=None, campaign_id=None, language="en",
                      otp_button=False):
        """Auth templates: code as body {{1}}; copy-code button templates
        also need it as button URL param (otp_button=True)."""
        log_body = f"Template '{template}' params={params or []}"
        blocked = self._guarded(conn, phone, log_body, customer_id, campaign_id)
        if blocked:
            return blocked
        components = []
        if params:
            components.append({
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in params]})
        if otp_button and params:
            components.append({
                "type": "button", "sub_type": "url", "index": "0",
                "parameters": [{"type": "text", "text": str(params[0])}]})
        return self._send(conn, phone, {
            "messaging_product": "whatsapp", "to": self._wa_id(phone),
            "type": "template",
            "template": {"name": template, "language": {"code": language},
                         "components": components}},
            log_body, customer_id, campaign_id)

    def _send(self, conn, phone, payload, log_body, customer_id, campaign_id):
        try:
            resp = self._post(payload)
            if isinstance(resp, dict) and resp.get("error"):
                status, detail = "failed", parse_meta_error(resp)
            else:
                status = "sent"
                detail = (resp.get("messages") or [{}])[0].get("id", "")
        except Exception as e:
            status, detail = "failed", parse_meta_error(e)
        _log(conn, campaign_id, customer_id, "whatsapp", log_body, status, detail)
        return {"provider": self.name, "status": status, "phone": phone,
                "detail": detail}


def get_provider(settings=None):
    s = settings or settings_from_env()
    if s.get("token") and s.get("phone_number_id"):
        return WhatsAppCloudProvider(
            s["token"], s["phone_number_id"], s.get("api_version", "v21.0"),
            transport=s.get("transport"),
            demo_recipients=s.get("demo_recipients"))
    return MockProvider()


def provider_status(settings=None):
    """Admin-safe status: no token, masked phone_number_id."""
    s = settings or settings_from_env()
    cloud = bool(s.get("token") and s.get("phone_number_id"))
    pid = str(s.get("phone_number_id") or "")
    return {
        "provider": "whatsapp_cloud" if cloud else "whatsapp_mock",
        "cloud_configured": cloud,
        "phone_number_id_masked": ("…" + pid[-4:]) if len(pid) > 4 else ("set" if pid else ""),
        "otp_template": s.get("otp_template", "cafeflow_otp"),
        "otp_language": s.get("otp_language", "en"),
        "otp_button": bool(s.get("otp_button")),
        "offer_template": s.get("offer_template", "") or "(none — text in demo mode)",
        "demo_text_fallback": bool(s.get("demo_text")),
        "demo_recipients_count": len(s.get("demo_recipients") or []),
        "demo_guard_active": bool(s.get("demo_recipients")),
    }


def send_message(conn, phone, body, customer_id=None, campaign_id=None,
                 settings=None, template=None, template_params=None,
                 kind=None, offer_params=None):
    """kind='otp': auth template + optional demo text fallback.
    kind='offer': offer template [name, discount, code, expiry] when set.
    Mock unchanged."""
    s = settings if settings is not None else settings_from_env()
    provider = get_provider(s)
    if not isinstance(provider, WhatsAppCloudProvider):
        return provider.send_text(conn, phone, body, customer_id=customer_id,
                                  campaign_id=campaign_id)
    if kind == "otp":
        result = provider.send_template(
            conn, phone, s.get("otp_template", "cafeflow_otp"), template_params,
            customer_id=customer_id, campaign_id=campaign_id,
            language=s.get("otp_language", "en"),
            otp_button=bool(s.get("otp_button")))
        if result["status"] == "failed" and s.get("demo_text"):
            fb = provider.send_text(conn, phone, body,
                                    customer_id=customer_id,
                                    campaign_id=campaign_id)
            fb["fallback_from_template"] = result.get("detail", "")
            return fb
        return result
    if kind == "offer" and s.get("offer_template"):
        return provider.send_template(
            conn, phone, s["offer_template"], offer_params or template_params,
            customer_id=customer_id, campaign_id=campaign_id,
            language=s.get("offer_language", "en"))
    if template:
        return provider.send_template(
            conn, phone, template, template_params,
            customer_id=customer_id, campaign_id=campaign_id)
    return provider.send_text(conn, phone, body, customer_id=customer_id,
                              campaign_id=campaign_id)
