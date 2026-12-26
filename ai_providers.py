"""Optional AI providers (Groq + Gemini), env-gated, server-side only.

Keys come from Render env (GROQ_API_KEY / GEMINI_API_KEY) via Flask config.
They are never returned to the browser, never logged, and never stored in
the DB. Every caller must work without them (rule-based / theme-pack
fallback, clearly labelled). Transport is injectable for tests so no test
ever touches the network or a real key.

Safety contract:
- Groq only *classifies* an owner question into an allowlisted intent +
  sanitised params, or drafts short banner copy. It never writes SQL and
  its output is validated against allowlists before use.
- Gemini only generates a banner background image (no text in image);
  exact offer text/coupon are drawn by our own SVG template.
"""
import json
import os
import urllib.error
import urllib.request

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              "{model}:generateContent")


class ProviderError(Exception):
    """Provider unreachable/misconfigured -> caller falls back. The message
    never contains the API key or raw provider payload."""


def settings_from_config(config):
    get = config.get if hasattr(config, "get") else lambda k, d=None: d
    clean = lambda v: str(v or "").strip().strip('"').strip("'").strip()
    return {
        "groq_api_key": clean(get("GROQ_API_KEY", "")),
        "groq_model": clean(get("GROQ_MODEL", "")) or "llama-3.1-8b-instant",
        "gemini_api_key": clean(get("GEMINI_API_KEY", "")),
        "gemini_image_model": get("GEMINI_IMAGE_MODEL", "")
        or "gemini-2.5-flash-image",
        "transport": get("AI_TRANSPORT"),
    }


def settings_from_env():
    return settings_from_config(os.environ)


def provider_status(settings):
    """Booleans only — safe to show the owner in admin."""
    return {
        "groq_configured": bool(settings and settings.get("groq_api_key")),
        "groq_model": (settings or {}).get("groq_model"),
        "gemini_configured": bool(settings and settings.get("gemini_api_key")),
        "gemini_image_model": (settings or {}).get("gemini_image_model"),
    }


def _post_json(url, payload, headers, transport, timeout=20):
    if transport is not None:
        return transport(url, payload, headers)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        # Safe diagnostics: HTTP status + provider error code/message only.
        # Never the key, request payload, or headers.
        detail = ""
        try:
            body = json.loads(e.read().decode())
            err = body.get("error") or {}
            if isinstance(err, dict):
                detail = f" {err.get('code') or err.get('status') or ''} {err.get('message', '')}".strip()
            elif isinstance(err, str):
                detail = err
        except Exception:
            pass
        raise ProviderError(
            f"AI provider HTTP {e.code}{(': ' + detail[:180]) if detail else ''}")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ProviderError(f"AI provider request failed ({type(e).__name__}).")


def groq_chat_json(settings, system, user, timeout=4):
    """One Groq chat call expecting a JSON object back. Raises ProviderError
    when unconfigured or on any failure; callers fall back to rules."""
    if not settings or not settings.get("groq_api_key"):
        raise ProviderError("Groq is not configured (GROQ_API_KEY unset).")
    payload = {
        "model": settings["groq_model"],
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    data = _post_json(
        GROQ_URL, payload,
        {"Authorization": f"Bearer {settings['groq_api_key']}"},
        settings.get("transport"), timeout=timeout)
    try:
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderError("Groq returned an unusable response.")
    if not isinstance(parsed, dict):
        raise ProviderError("Groq returned an unusable response.")
    return parsed


def gemini_banner_image(settings, image_prompt, timeout=30):
    """Generate a banner background image. Returns a data URI string.
    Raises ProviderError when unconfigured/failing; caller falls back to a
    pre-designed theme-pack photo, clearly labelled."""
    if not settings or not settings.get("gemini_api_key"):
        raise ProviderError("Gemini is not configured (GEMINI_API_KEY unset).")
    model = settings["gemini_image_model"]
    payload = {
        "contents": [{"parts": [{"text": image_prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    data = _post_json(
        GEMINI_URL.format(model=model), payload,
        {"x-goog-api-key": settings["gemini_api_key"]},
        settings.get("transport"), timeout=timeout)
    try:
        parts = data["candidates"][0]["content"]["parts"]
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") \
                    or "image/png"
                if mime not in ("image/png", "image/jpeg", "image/webp"):
                    raise ProviderError("Gemini returned an unsupported image.")
                b64 = inline["data"]
                # Cap stored size (~2.2MB of base64) so the demo DB and the
                # public banner JSON stay light.
                return compress_image_data_uri(mime, b64)
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    raise ProviderError("Gemini returned no image.")


def compress_image_data_uri(mime, b64, max_width=1200, quality=78):
    """Resize/re-encode a generated banner image to JPEG (WebP when the
    encoder is available) so the public banner payload stays small and
    fast. Falls back to the original (size-capped) if Pillow is absent."""
    import base64
    import io
    raw = base64.b64decode(b64)
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        if img.width > max_width:
            img = img.resize(
                (max_width, round(img.height * max_width / img.width)),
                Image.LANCZOS)
        buf = io.BytesIO()
        try:
            img.save(buf, "WEBP", quality=quality, method=4)
            out_mime = "image/webp"
        except Exception:
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality, optimize=True)
            out_mime = "image/jpeg"
        data = buf.getvalue()
        # Only keep the compressed version when it actually helps.
        if len(data) < len(raw):
            return (f"data:{out_mime};base64,"
                    + base64.b64encode(data).decode())
    except Exception:
        pass
    if len(b64) > 3_000_000:
        raise ProviderError("Gemini image was too large to store.")
    return f"data:{mime};base64,{b64}"
