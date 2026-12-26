"""Inbound WhatsApp reply flow (Twilio webhook, free-form TwiML).

Why inbound: Twilio trial senders reject business-initiated free-form
messages (error 21654, template required) and trial accounts cannot
create templates. But when the customer messages first, a 24-hour
session window opens and replies inside it are free-form — no template,
no upgrade. Twilio POSTs the inbound message to
POST /api/whatsapp/inbound and we answer with TwiML <Message>, which
Twilio delivers as the reply.

Security: when TWILIO_AUTH_TOKEN is configured, every request must carry
a valid X-Twilio-Signature (HMAC-SHA1 over the exact webhook URL plus
the sorted POST params, keyed with the auth token). Invalid/missing
signature -> 403, nothing replied. The token itself is never logged.
"""
import base64
import hashlib
import hmac
import re
from xml.sax.saxutils import escape as xml_escape

import core
import messaging

SITE = "https://cafeflow-ai.onrender.com"
BOOKING_URL = SITE + "/#reserve"
ORDER_URL = SITE + "/order"


def twilio_signature(auth_token, url, params):
    """Twilio's documented algorithm: url + each sorted POST param
    key+value concatenated, HMAC-SHA1 with auth token, base64."""
    data = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(auth_token.encode(), data.encode(),
                      hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def signature_valid(auth_token, urls, params, provided):
    """True if `provided` matches the signature for any candidate URL.

    Behind Render's proxy the app may see http:// while Twilio signed
    the public https:// webhook URL, so callers pass every plausible
    reconstruction of the URL Twilio was configured with."""
    if not auth_token or not provided:
        return False
    return any(hmac.compare_digest(
        twilio_signature(auth_token, url, params), provided)
        for url in dict.fromkeys(urls) if url)


def twiml(message):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f"<Response><Message>{xml_escape(message)}</Message></Response>")


def _has(text, *words):
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def detect_intent(body):
    text = (body or "").strip().lower()
    if _has(text, "offer", "offers", "coupon", "discount", "deal", "promo"):
        return "offer"
    if _has(text, "book", "booking", "reserve", "reservation", "table"):
        return "book"
    if _has(text, "order", "ordering"):
        return "order"
    if _has(text, "menu", "hi", "hello", "hey", "namaste", "price",
            "prices", "food", "coffee"):
        return "menu"
    return "help"


def _menu_reply():
    items = "\n".join(
        f"• {m['item']} — ₹{m['price']}" for m in core.MENU[:5])
    return (f"Hi! Welcome to {core.CAFE_INFO['name']} ☕\n"
            f"Menu highlights:\n{items}\n"
            f"Full menu + book a table: {SITE}\n"
            f"Reply BOOK to reserve, OFFER for today's deal, "
            f"ORDER to order at your table.")


def _offer_reply(conn):
    import banner_designer
    banner = banner_designer.active_banner(conn)
    if banner and banner.get("coupon_code"):
        lines = [f"🎉 {banner['headline']}"]
        if banner.get("subheadline"):
            lines.append(banner["subheadline"])
        lines.append(f"Use code {banner['coupon_code']} "
                     f"(valid till {banner['ends_on']}).")
        lines.append(f"Book here: {BOOKING_URL}")
        return "\n".join(lines)
    offers = core.list_public_offers(conn)
    if offers:
        o = offers[0]
        return (f"🎉 {o['title']}\n"
                f"Use code {o['coupon_code']} (valid till {o['ends_on']}).\n"
                f"Book here: {BOOKING_URL}")
    return ("No live offer right now — we post new ones on the website "
            f"first: {SITE}\nReply MENU to see today's highlights.")


def reply_for(conn, body):
    """(intent, reply_text) for an inbound WhatsApp message."""
    intent = detect_intent(body)
    if intent == "menu":
        return intent, _menu_reply()
    if intent == "book":
        return intent, (
            "Reserve your table here (same-day free; future dates need a "
            "₹300/₹500 token, adjusted in your bill):\n"
            f"{BOOKING_URL}\n"
            "You'll get a check-in PIN — show it at the counter when "
            "you arrive.")
    if intent == "offer":
        return intent, _offer_reply(conn)
    if intent == "order":
        return intent, (
            "Ordering at your table? Scan the QR code on the table, or "
            f"open: {ORDER_URL}\n"
            "Your order goes straight to our kitchen.")
    return intent, (
        f"Hi! This is {core.CAFE_INFO['name']}. Reply with:\n"
        "MENU — today's highlights\n"
        "BOOK — reserve a table\n"
        "OFFER — current deal + coupon\n"
        "ORDER — order at your table\n"
        f"Or visit {SITE}")


def handle_inbound(conn, from_phone, body, message_sid=""):
    """Log inbound + outbound and return the TwiML reply string."""
    phone = messaging.normalize_wa_id(
        str(from_phone or "").replace("whatsapp:", ""))
    text = (body or "").strip()
    intent, reply = reply_for(conn, text)
    messaging._log(conn, None, None, "whatsapp_inbound",
                   text[:1000], "received",
                   f"from=…{phone[-4:]} intent={intent} "
                   f"sid={message_sid}"[:300])
    messaging._log(conn, None, None, "whatsapp_inbound_reply",
                   reply[:1000], "replied",
                   f"to=…{phone[-4:]} intent={intent}"[:300])
    conn.commit()
    return twiml(reply)
