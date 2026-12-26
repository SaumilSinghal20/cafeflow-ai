"""AI Banner / Template Designer — owner prompt -> template -> preview ->
owner approves with HIS coupon code -> published live to homepage + QR
ordering screen automatically. No developer call needed.

How it works:
- The prompt is parsed for festival/theme pack, layout, colours, greeting/
  headline, offer (% off + category) and dates. Parsing is rule-based;
  if GROQ_API_KEY is set, Groq may draft headline/copy (validated, length-
  capped, escaped) — it can never invent a coupon code or discount.
- The banner itself is a generated SVG template (layout + palette + exact
  text drawn by code). The image area uses a pre-designed theme-pack photo
  by default; if GEMINI_API_KEY is set, Gemini generates the background
  image (no text in image) and it is embedded. Provider is labelled.
- Preview saves a draft version. Publish requires the owner's coupon code
  (core._require_owner_coupon), creates/reuses the offer with per-customer
  and optional total redemption limits, and the banner goes live by date
  range. It auto-expires after the end date (checked on read, IST).
- Version history is kept; unpublish and rollback to an older version are
  owner actions. Rollback reuses that version's coupon/offer.
"""
import hashlib
import html
import json
import re
import threading
import time
from datetime import timedelta

import ai_providers
import core
import coupons
import themes

SCHEMA = """
CREATE TABLE IF NOT EXISTS banner_templates (
    id INTEGER PRIMARY KEY,
    version INTEGER NOT NULL,
    prompt TEXT NOT NULL,
    headline TEXT NOT NULL,
    subheadline TEXT,
    greeting TEXT,
    layout TEXT NOT NULL DEFAULT 'split',
    pack TEXT,
    palette TEXT NOT NULL,              -- JSON {bg, panel, ink, accent}
    image_kind TEXT NOT NULL DEFAULT 'pack_photo',  -- pack_photo | gemini
    image_url TEXT,
    provider TEXT NOT NULL DEFAULT 'rules+pack',
    discount_percent INTEGER,
    category TEXT,
    coupon_code TEXT,
    offer_id INTEGER REFERENCES offers(id),
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    per_customer_limit INTEGER NOT NULL DEFAULT 1,
    total_redemption_limit INTEGER,
    status TEXT NOT NULL DEFAULT 'draft',  -- draft|published|off|expired
    generation_status TEXT NOT NULL DEFAULT 'ready',  -- pending|ready|fallback
    prompt_hash TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    published_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_banner_status ON banner_templates(status, starts_on, ends_on);
"""

# Category -> real cafe photo (Pexels CDN, same verified set as orders.py).
PHOTOS = {
    "coffee": "https://images.pexels.com/photos/9454726/pexels-photo-9454726.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "desserts": "https://images.pexels.com/photos/9778158/pexels-photo-9778158.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "pasta": "https://images.pexels.com/photos/19098019/pexels-photo-19098019.png?auto=compress&cs=tinysrgb&w=1200",
    "breakfast": "https://images.pexels.com/photos/312420/pexels-photo-312420.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "everything": "https://images.pexels.com/photos/35135152/pexels-photo-35135152.jpeg?auto=compress&cs=tinysrgb&w=1200",
}

NAMED_COLOURS = {
    "green": ("#17452e", "#fdfaf1", "#1d2b1f", "#a9761f"),
    "red": ("#7a1f1f", "#fdf3ec", "#33150f", "#c98a2d"),
    "maroon": ("#5c1a24", "#fdf3ec", "#33150f", "#c98a2d"),
    "blue": ("#232946", "#f2f4fa", "#1a1e33", "#a9761f"),
    "navy": ("#1d2742", "#f2f4fa", "#161c30", "#c9a227"),
    "pink": ("#6d213c", "#fdf5f5", "#3a1420", "#b04a5a"),
    "gold": ("#5c430e", "#fdf6e3", "#33270a", "#b8860b"),
    "golden": ("#5c430e", "#fdf6e3", "#33270a", "#b8860b"),
    "orange": ("#8a3b0e", "#fdf3e7", "#3a1d08", "#c2540a"),
    "brown": ("#4a2f1d", "#faf3ea", "#2b1a0f", "#a9761f"),
    "cream": ("#f4efe2", "#fffdf6", "#2b2118", "#a9761f"),
    "black": ("#1c1a17", "#f4efe2", "#171512", "#c9a227"),
    "dark": ("#1c1a17", "#f4efe2", "#171512", "#c9a227"),
    "purple": ("#3d2a56", "#f5f1fa", "#241839", "#9a7bc8"),
    "teal": ("#134e4a", "#eef7f5", "#0d2f2c", "#c98a2d"),
}
DEFAULT_PALETTE = ("#17452e", "#fdfaf1", "#1d2b1f", "#a9761f")
LAYOUTS = ("split", "centered", "photo-right", "minimal")


class BannerError(ValueError):
    pass


def ensure_banner_schema(conn):
    conn.executescript(SCHEMA)
    for col, ddl in [("generation_status", "TEXT NOT NULL DEFAULT 'ready'"),
                     ("prompt_hash", "TEXT")]:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(banner_templates)")]
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE banner_templates ADD COLUMN {col} {ddl}")
    # Total redemption cap on offers (additive migration).
    coupons.ensure_coupon_schema(conn)
    conn.commit()


def _clean_text(text, max_len):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:max_len].strip()


def parse_banner_prompt(prompt, conn=None, settings=None):
    """Rule-based template parse. Never extracts/invents a coupon code —
    even if the prompt mentions one, the owner must enter it separately."""
    text = (prompt or "").strip()
    if not text:
        raise BannerError(
            "Describe the banner, e.g. 'Diwali banner, deep green and gold, "
            "split layout, 20% off desserts 20-22 Oct, headline: Diyas, "
            "coffee and quiet corners'.")
    low = text.lower()

    pack = next((v for k, v in themes.ALIASES.items() if k in low), None)
    layout = "split"
    if any(w in low for w in ("center", "centre", "centered", "centred")):
        layout = "centered"
    elif any(w in low for w in ("photo right", "image right", "right side photo")):
        layout = "photo-right"
    elif "minimal" in low:
        layout = "minimal"

    palette = None
    for name, colours in NAMED_COLOURS.items():
        if re.search(rf"\b{name}\b", low):
            palette = colours
            break
    if palette is None and pack:
        v = themes.PACKS[pack]["vars"]
        palette = (v["--green"], v["--paper"], "#241a10", v["--caramel"])
    palette = palette or DEFAULT_PALETTE

    # Offer + dates: reuse the tested parsers.
    discount, category = None, "everything"
    starts = ends = None
    if pack:
        try:
            parsed_theme = themes.parse_theme_prompt(text)
            discount = parsed_theme["discount_percent"]
            category = parsed_theme["category"] or category
            starts, ends = parsed_theme["starts_on"], parsed_theme["ends_on"]
        except ValueError:
            pass
    if discount is None:
        try:
            parsed_offer = core.parse_offer_prompt(text)
            discount = parsed_offer["discount_percent"]
            category = parsed_offer["category"]
            starts, ends = parsed_offer["starts_on"], parsed_offer["ends_on"]
        except ValueError:
            pass
    # Coupon Builder v2 rules (dishes/min/cap/flat/full) from prompt.
    rules, parser = coupons.parse_prompt_rules(
        text, conn=conn, settings=settings)
    if rules:
        discount = rules["discount_percent"]
        category = (", ".join(rules["eligible_categories"])
                    if rules["eligible_type"] == "categories"
                    else "selected dishes"
                    if rules["eligible_type"] == "items" else "everything")
    if starts is None:
        s, e = themes._parse_dates(text, pack)
        starts, ends = s.isoformat(), e.isoformat()
    if ends < starts:
        raise BannerError("End date is before start date.")

    # Headline: explicit 'headline: ...' or quoted text, else greeting/offer.
    headline = None
    m = re.search(r"headline\s*[:\-]\s*([^.;\n]+)", text, re.I)
    if m:
        headline = _clean_text(m.group(1), 70)
    if not headline:
        m = re.search(r"[\"“]([^\"”]{4,70})[\"”]", text)
        if m:
            headline = _clean_text(m.group(1), 70)
    greeting = themes.PACKS[pack]["greeting"] if pack else None
    if not headline:
        headline = greeting or (
            f"{discount}% off {category}" if discount else "Brew & Bean")
    subheadline = None
    m = re.search(r"(?:subheadline|subtitle|tagline)\s*[:\-]\s*([^.;\n]+)",
                  text, re.I)
    if m:
        subheadline = _clean_text(m.group(1), 90)
    if not subheadline:
        if rules:
            subheadline = f"{rules['terms']} — show the code at billing"
        elif discount:
            subheadline = f"{discount}% off {category} — show the code at billing"
        elif pack:
            subheadline = themes.PACKS[pack]["spotlight"]
        else:
            subheadline = "Fresh coffee, warm bakes, quiet corners"

    photo_key = "everything"
    for key in PHOTOS:
        if key in (category or ""):
            photo_key = key
            break
    if "coffee" in (category or ""):
        photo_key = "coffee"

    return {
        "prompt": text, "pack": pack, "layout": layout,
        "palette": {"bg": palette[0], "panel": palette[1],
                    "ink": palette[2], "accent": palette[3]},
        "headline": headline, "subheadline": subheadline,
        "greeting": greeting, "discount_percent": discount,
        "category": category, "coupon_rules": rules,
        "terms": rules["terms"] if rules else "", "parser": parser,
        "starts_on": starts, "ends_on": ends,
        "image_kind": "pack_photo", "image_url": PHOTOS[photo_key],
        "provider": "rules+pack",
        "needs_coupon_code": True,
        "note": "Preview only. Enter your own coupon code to publish — "
                "the system never invents one.",
    }


def _groq_copy(settings, parsed):
    """Optional Groq headline/subheadline draft. Validated + capped; any
    failure keeps the rule-based copy. Returns True if copy was replaced."""
    system = ("You write short cafe banner copy. Reply JSON only: "
              "{\"headline\": \"max 8 words\", \"subheadline\": \"max 14 words\"}. "
              "No coupon codes, no prices, no discount numbers, no emojis.")
    user = (f"Festival/theme: {parsed.get('pack') or 'general'}. "
            f"Offer category: {parsed.get('category')}. "
            f"Owner prompt: {parsed['prompt'][:300]}")
    data = ai_providers.groq_chat_json(settings, system, user)
    headline = _clean_text(data.get("headline"), 70)
    sub = _clean_text(data.get("subheadline"), 90)
    # Reject copy that smuggles a code/discount the owner did not set.
    if not headline or re.search(r"\d+\s*%|\b[A-Z]{3,}\d{2,}\b", headline + sub):
        return False
    parsed["headline"] = headline
    if sub:
        parsed["subheadline"] = sub
    return True


def render_svg(template):
    """Generated SVG banner template. All text escaped; coupon shown only
    when the owner has entered one (published template)."""
    p = template["palette"] if isinstance(template["palette"], dict) \
        else json.loads(template["palette"])
    headline = html.escape(template["headline"] or "")
    sub = html.escape(template.get("subheadline") or "")
    coupon = html.escape(template.get("coupon_code") or "")
    dates = html.escape(f"{template['starts_on']} to {template['ends_on']}")
    img = html.escape(template.get("image_url") or "", quote=True)
    layout = template.get("layout") or "split"
    W, H = 1200, 675
    if layout == "centered":
        image = (f'<image href="{img}" x="0" y="0" width="{W}" height="{H}" '
                 f'preserveAspectRatio="xMidYMid slice" opacity="0.35"/>'
                 if img else "")
        body = f"""
  <rect width="{W}" height="{H}" fill="{p['bg']}"/>{image}
  <rect x="180" y="120" width="840" height="435" rx="18" fill="{p['panel']}"/>
  <text x="600" y="270" text-anchor="middle" font-family="Georgia,serif"
        font-size="64" fill="{p['ink']}">{headline}</text>
  <text x="600" y="345" text-anchor="middle" font-family="Helvetica,Arial"
        font-size="30" fill="{p['accent']}">{sub}</text>
  {f'<text x="600" y="445" text-anchor="middle" font-family="Helvetica,Arial" font-weight="bold" font-size="40" fill="{p["ink"]}">Code: {coupon}</text>' if coupon else ''}
  <text x="600" y="515" text-anchor="middle" font-family="Helvetica,Arial"
        font-size="22" fill="{p['accent']}">{dates}</text>"""
    elif layout == "minimal":
        body = f"""
  <rect width="{W}" height="{H}" fill="{p['panel']}"/>
  <rect x="0" y="0" width="14" height="{H}" fill="{p['accent']}"/>
  <text x="90" y="280" font-family="Georgia,serif" font-size="72"
        fill="{p['ink']}">{headline}</text>
  <text x="92" y="360" font-family="Helvetica,Arial" font-size="30"
        fill="{p['accent']}">{sub}</text>
  {f'<text x="92" y="460" font-family="Helvetica,Arial" font-weight="bold" font-size="38" fill="{p["ink"]}">Code: {coupon}</text>' if coupon else ''}
  <text x="92" y="540" font-family="Helvetica,Arial" font-size="22"
        fill="{p['accent']}">{dates}</text>"""
    else:  # split / photo-right
        panel_x, img_x = (0, 560) if layout == "split" else (640, 0)
        text_x = panel_x + 70
        image = (f'<image href="{img}" x="{img_x}" y="0" width="640" '
                 f'height="{H}" preserveAspectRatio="xMidYMid slice"/>'
                 if img else
                 f'<rect x="{img_x}" y="0" width="640" height="{H}" '
                 f'fill="{p["accent"]}"/>')
        body = f"""
  <rect width="{W}" height="{H}" fill="{p['bg']}"/>{image}
  <rect x="{panel_x}" y="0" width="560" height="{H}" fill="{p['panel']}"/>
  <text x="{text_x}" y="250" font-family="Georgia,serif" font-size="58"
        fill="{p['ink']}">{_wrap_svg(headline, text_x, 250, 58, p['ink'])}</text>
  <text x="{text_x}" y="400" font-family="Helvetica,Arial" font-size="27"
        fill="{p['accent']}">{sub}</text>
  {f'<rect x="{text_x}" y="440" width="330" height="72" rx="10" fill="none" stroke="{p["accent"]}" stroke-width="3" stroke-dasharray="9 7"/><text x="{text_x + 165}" y="488" text-anchor="middle" font-family="Helvetica,Arial" font-weight="bold" font-size="36" fill="{p["ink"]}">{coupon}</text>' if coupon else ''}
  <text x="{text_x}" y="575" font-family="Helvetica,Arial" font-size="22"
        fill="{p['accent']}">{dates}</text>"""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
            f'role="img" aria-label="{headline}">{body}</svg>')


def _wrap_svg(text, x, y, size, fill):
    """Very small word-wrap for the split layout headline (2 lines max)."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > 22 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    if len(lines) <= 1:
        return text
    return "".join(
        f'<tspan x="{x}" dy="{0 if i == 0 else size + 8}">{line}</tspan>'
        for i, line in enumerate(lines[:2]))


def _row_dict(row):
    d = dict(row)
    d["palette"] = json.loads(d["palette"])
    try:
        d["coupon_rules"] = json.loads(d.get("coupon_rules") or "{}") or None
    except Exception:
        d["coupon_rules"] = None
    d["terms"] = (d["coupon_rules"] or {}).get("terms", "")
    d["svg"] = render_svg(d)
    return d


def _prompt_hash(prompt):
    norm = re.sub(r"\s+", " ", (prompt or "").strip().lower())
    return hashlib.sha256(norm.encode()).hexdigest()


def _enrich(conn, template_id, parsed, settings, use_gemini):
    """Groq copy + Gemini image enrichment. Runs in a background thread
    (own DB connection) or inline in tests. Cache: an identical earlier
    prompt reuses its generated image/copy with zero provider calls."""
    provider_parts = ["rules"]
    updates = {}
    cached = conn.execute(
        """SELECT headline, subheadline, image_kind, image_url
           FROM banner_templates
           WHERE prompt_hash = ? AND id != ? AND generation_status = 'ready'
           ORDER BY id DESC LIMIT 1""",
        (_prompt_hash(parsed["prompt"]), template_id)).fetchone()
    if cached and cached["image_kind"] == "gemini":
        updates.update({"headline": cached["headline"],
                        "subheadline": cached["subheadline"],
                        "image_kind": "gemini",
                        "image_url": cached["image_url"]})
        provider_parts.append("cache")
    else:
        if settings and settings.get("groq_api_key"):
            try:
                if _groq_copy(settings, parsed):
                    updates.update({"headline": parsed["headline"],
                                    "subheadline": parsed["subheadline"]})
                    provider_parts.append("groq-copy")
            except ai_providers.ProviderError as e:
                provider_parts.append(f"groq-unavailable[{e}]")
        if use_gemini and settings and settings.get("gemini_api_key"):
            try:
                image_prompt = (
                    "Warm, authentic cafe photograph for a festival banner "
                    f"background, theme: {parsed.get('pack') or 'cosy cafe'}, "
                    f"subject: {parsed.get('category') or 'coffee and bakes'}, "
                    "soft natural light, real photography, no text, no words, "
                    "no logos, no people faces, wide 16:9 composition with "
                    "calm negative space on one side.")
                updates.update({
                    "image_url": ai_providers.gemini_banner_image(
                        settings, image_prompt),
                    "image_kind": "gemini"})
                provider_parts.append("gemini-image")
            except ai_providers.ProviderError as e:
                provider_parts.append(f"gemini-unavailable[{e}]-pack-photo")
    if updates.get("image_kind") != "gemini" and "cache" not in provider_parts:
        provider_parts.append("pack-photo")
    updates["provider"] = "+".join(provider_parts)
    updates["generation_status"] = (
        "ready" if any(x in provider_parts
                       for x in ("gemini-image", "groq-copy", "cache"))
        else "fallback")
    sets = ", ".join(f"{k} = ?" for k in updates)
    conn.execute(f"UPDATE banner_templates SET {sets} WHERE id = ?",
                 (*updates.values(), template_id))
    conn.commit()


def _enrich_async(db_path, template_id, parsed, settings, use_gemini):
    def run():
        import core as _core
        conn = _core.connect(db_path)
        try:
            _enrich(conn, template_id, parsed, settings, use_gemini)
        except Exception:
            try:
                conn.execute(
                    "UPDATE banner_templates SET generation_status='fallback' "
                    "WHERE id = ?", (template_id,))
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    threading.Thread(target=run, daemon=True,
                     name=f"banner-enrich-{template_id}").start()


def design_preview(conn, prompt, coupon_code=None, per_customer_limit=1,
                   total_redemption_limit=None, created_by="owner",
                   settings=None, use_gemini=True, async_enrich=True,
                   rules_override=None):
    """INSTANT preview: rule-based template + pack photo returned in
    milliseconds as a DRAFT version. Groq copy / Gemini image enrich in
    the background (poll generation_status); identical prompts hit the
    cache. Coupon optional here; publish enforces it."""
    started = time.perf_counter()
    ensure_banner_schema(conn)
    parsed = parse_banner_prompt(prompt, conn=conn, settings=settings)
    if rules_override:
        parsed["coupon_rules"] = coupons.normalize_rules(
            {**(parsed.get("coupon_rules") or {}), **rules_override},
            conn=conn)
        parsed["discount_percent"] = parsed["coupon_rules"]["discount_percent"]
        parsed["terms"] = parsed["coupon_rules"]["terms"]
    code = core._require_owner_coupon(coupon_code) if coupon_code else None
    per_limit = max(1, min(int(per_customer_limit or 1), 100))
    total_limit = (max(1, int(total_redemption_limit))
                   if total_redemption_limit else None)
    wants_ai = bool(settings and (settings.get("groq_api_key") or
                    (use_gemini and settings.get("gemini_api_key"))))
    version = (conn.execute(
        "SELECT COALESCE(MAX(version),0)+1 v FROM banner_templates"
    ).fetchone()["v"])
    cur = conn.execute(
        """INSERT INTO banner_templates
           (version, prompt, headline, subheadline, greeting, layout, pack,
            palette, image_kind, image_url, provider, discount_percent,
            category, coupon_code, starts_on, ends_on, per_customer_limit,
            total_redemption_limit, status, generation_status, prompt_hash,
            created_by, created_at, coupon_rules)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',?,?,?,?,?)""",
        (version, parsed["prompt"], parsed["headline"],
         parsed["subheadline"], parsed["greeting"], parsed["layout"],
         parsed["pack"], json.dumps(parsed["palette"]),
         "pack_photo", parsed["image_url"], "rules+pack-photo",
         parsed["discount_percent"], parsed["category"], code,
         parsed["starts_on"], parsed["ends_on"], per_limit, total_limit,
         "pending" if wants_ai else "ready", _prompt_hash(prompt),
         created_by, core._now(),
         json.dumps(parsed.get("coupon_rules") or {})))
    conn.commit()
    template_id = cur.lastrowid
    if wants_ai:
        if async_enrich:
            db_path = conn.execute("PRAGMA database_list").fetchone()[2]
            _enrich_async(db_path, template_id, parsed, settings, use_gemini)
        else:
            _enrich(conn, template_id, parsed, settings, use_gemini)
    out = generation_status(conn, template_id)
    out["timing_ms"] = round((time.perf_counter() - started) * 1000, 1)
    out["needs_coupon_code"] = not bool(code)
    out["note"] = parsed["note"]
    return out


def generation_status(conn, template_id):
    """Poll target for async enrichment + instant preview payload."""
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id = ?",
                       (template_id,)).fetchone()
    if not row:
        raise BannerError("Banner template not found.")
    out = _row_dict(row)
    out["image_label"] = (
        "AI-generated image (Gemini)" if out["image_kind"] == "gemini"
        else "Pre-designed theme-pack photo (no AI image)")
    out["svg_url"] = f"/api/banner/{out['id']}.svg"
    return out


def wait_generation(conn, template_id, timeout=10):
    """Test/helper: poll until enrichment finishes."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = generation_status(conn, template_id)
        if out["generation_status"] != "pending":
            return out
        time.sleep(0.05)
    return generation_status(conn, template_id)


def _publish_row(conn, row, coupon_code=None, rules_override=None):
    """Shared publish/rollback: ensure offer exists, mark published."""
    code = core._require_owner_coupon(coupon_code or row["coupon_code"])
    stored_rules = {}
    try:
        stored_rules = json.loads(row["coupon_rules"] or "{}")
    except Exception:
        stored_rules = {}
    if rules_override or stored_rules:
        base = {**stored_rules, **(rules_override or {})}
        if base.get("needs_full_discount_confirm") and not (
                rules_override and rules_override.get("confirm_full_discount")):
            raise BannerError(
                "Full discount makes eligible items free. Confirm it in "
                "the coupon builder before publishing.")
        rules = coupons.normalize_rules(base, conn=conn)
    elif row["discount_percent"]:
        rules = coupons.normalize_rules(
            {"discount_type": "percent",
             "discount_percent": row["discount_percent"]}, conn=conn)
        # Legacy category scope preserved (all coffees/desserts/...) via
        # the offers.category column + rules_from_offer legacy handling.
        if row["category"] and row["category"] != "everything":
            rules["legacy_category"] = row["category"].lower()
            rules["terms"] = (f"{row['discount_percent']}% off "
                              f"{row['category']}")
    else:
        raise BannerError(
            "This banner has no discount in its prompt (e.g. '20% off "
            "desserts'). Add one before publishing so the coupon works.")
    offer_id = row["offer_id"]
    existing = conn.execute("SELECT * FROM offers WHERE coupon_code = ?",
                            (code,)).fetchone()
    if existing and existing["id"] != offer_id:
        raise BannerError(
            f"Coupon code {code} already exists. Choose another.")
    starts, ends = row["starts_on"], row["ends_on"]
    if ends < core.today().isoformat():
        # Rollback of an expired banner: revive for 7 days from today.
        starts = core.today().isoformat()
        ends = (core.today() + timedelta(days=6)).isoformat()
    title = f"{row['headline']} — {rules['terms']}"
    if offer_id and existing:
        coupons.update_offer_rules(
            conn, offer_id, title, rules, starts, ends,
            row["per_customer_limit"], row["total_redemption_limit"],
            banner_prompt=row["prompt"],
            category=rules.get("legacy_category"))
    else:
        offer_id = coupons.insert_offer(
            conn, title, code, rules, "public", starts, ends,
            row["per_customer_limit"], row["total_redemption_limit"],
            banner_prompt=row["prompt"],
            category=rules.get("legacy_category"))
    conn.execute(
        """UPDATE banner_templates
           SET status='published', coupon_code=?, offer_id=?, starts_on=?,
               ends_on=?, published_at=?, coupon_rules=?,
               discount_percent=? WHERE id=?""",
        (code, offer_id, starts, ends, core._now(),
         json.dumps(rules), rules["discount_percent"], row["id"]))
    conn.commit()
    return _row_dict(conn.execute(
        "SELECT * FROM banner_templates WHERE id = ?",
        (row["id"],)).fetchone())


def publish_banner(conn, template_id, coupon_code=None, rules_override=None):
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id = ?",
                       (template_id,)).fetchone()
    if not row:
        raise BannerError("Banner template not found. Preview one first.")
    out = _publish_row(conn, row, coupon_code, rules_override=rules_override)
    out["message"] = (f"Banner v{out['version']} published with your code "
                      f"{out['coupon_code']}, live {out['starts_on']} to "
                      f"{out['ends_on']} on the homepage and QR ordering "
                      f"screen, then it auto-expires.")
    return out


def unpublish_banner(conn, template_id):
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id = ?",
                       (template_id,)).fetchone()
    if not row:
        raise BannerError("Banner template not found.")
    conn.execute("UPDATE banner_templates SET status='off' WHERE id = ?",
                 (template_id,))
    conn.commit()
    return {"ok": True, "id": template_id, "status": "off",
            "message": "Banner unpublished. The offer/coupon stays valid "
                       "until its end date unless you let it expire."}


def rollback_banner(conn, template_id):
    """Re-publish an older version (reuses its owner coupon/offer)."""
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id = ?",
                       (template_id,)).fetchone()
    if not row:
        raise BannerError("Banner template not found.")
    if not row["coupon_code"]:
        raise BannerError(
            "That version was never published with a coupon code, so there "
            "is nothing to roll back to. Publish it first.")
    out = _publish_row(conn, row, row["coupon_code"])
    out["message"] = f"Rolled back to banner v{out['version']} " \
                     f"(code {out['coupon_code']}), live till {out['ends_on']}."
    return out


def banner_history(conn, limit=20):
    ensure_banner_schema(conn)
    rows = conn.execute(
        "SELECT * FROM banner_templates ORDER BY version DESC LIMIT ?",
        (max(1, min(int(limit), 100)),)).fetchall()
    out = []
    for r in rows:
        d = _row_dict(r)
        # History list stays light: drop embedded Gemini data URI + SVG.
        if d["image_kind"] == "gemini":
            d["image_url"] = None
            d["svg"] = None
        out.append(d)
    return {"banners": out, "active": active_banner(conn)}


def active_banner(conn, on=None):
    """Currently live banner or None. Auto-expire on read (IST); the newest
    published version inside its date range wins."""
    ensure_banner_schema(conn)
    on = on or core.today()
    conn.execute(
        "UPDATE banner_templates SET status='expired' "
        "WHERE status='published' AND ends_on < ?", (on.isoformat(),))
    conn.commit()
    row = conn.execute(
        """SELECT * FROM banner_templates
           WHERE status='published' AND starts_on <= ? AND ends_on >= ?
           ORDER BY version DESC LIMIT 1""",
        (on.isoformat(), on.isoformat())).fetchone()
    if not row:
        return None
    d = _row_dict(row)
    d["image_label"] = (
        "AI-generated image (Gemini)" if d["image_kind"] == "gemini"
        else "Pre-designed theme-pack photo")
    d["svg_url"] = f"/api/banner/{d['id']}.svg"
    return d


def delete_banner(conn, template_id, staff_username="owner",
                  staff_role="owner"):
    """Soft-delete banner: removed from site immediately; version history,
    offer/redemptions and audit remain. Coupon itself is NOT deleted —
    delete the coupon separately if wanted."""
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id=?",
                       (template_id,)).fetchone()
    if not row:
        raise BannerError("Banner not found.")
    if row["status"] == "deleted":
        raise BannerError("Banner already deleted.")
    conn.execute("UPDATE banner_templates SET status='deleted' WHERE id=?",
                 (template_id,))
    audit_id = coupons.audit(
        conn, "banner", template_id,
        f"v{row['version']} {row['headline']}", "deleted",
        staff_username, staff_role, f"was {row['status']}")
    conn.commit()
    return {"ok": True, "id": template_id, "status": "deleted",
            "audit_id": audit_id,
            "message": "Banner deleted and removed from the website. "
                       "History is kept; the coupon code still works "
                       "unless you delete it too."}


def pause_banner(conn, template_id, staff_username="owner",
                 staff_role="owner"):
    ensure_banner_schema(conn)
    row = conn.execute("SELECT * FROM banner_templates WHERE id=?",
                       (template_id,)).fetchone()
    if not row or row["status"] == "deleted":
        raise BannerError("Banner not found or deleted.")
    conn.execute("UPDATE banner_templates SET status='off' WHERE id=?",
                 (template_id,))
    audit_id = coupons.audit(conn, "banner", template_id,
                             f"v{row['version']} {row['headline']}",
                             "paused", staff_username, staff_role)
    conn.commit()
    return {"ok": True, "id": template_id, "status": "off",
            "audit_id": audit_id}
