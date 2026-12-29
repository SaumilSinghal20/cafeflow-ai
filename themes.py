"""Festival theme packs by owner prompt (Phase B4, USP demo).

Owner prompt -> pick a pre-designed, brand-safe pack + extract offer/dates
-> preview -> owner enters coupon code (owner-only rule, enforced) ->
activate for a date range -> public site applies CSS variables + greeting
+ subtle canvas effect -> auto-reverts after end date (checked on read,
Asia/Kolkata). AI never rewrites layout/code; packs are tested in advance.
"""
import re
from datetime import date, timedelta

import core
import coupons

# CSS variable sets per pack. Keys match static/styles.css variables so the
# public site can apply them inline on <html> without a redesign.
PACKS = {
    "christmas": {
        "label": "Christmas", "greeting": "Merry Christmas from Brew & Bean",
        "effect": "snowfall", "spotlight": "Hot chocolate & Basque cheesecake",
        "vars": {"--green": "#17452e", "--green-2": "#1f5c3d",
                 "--caramel": "#9c2b2b", "--butter": "#e8c877",
                 "--bone": "#f4efe2", "--paper": "#fdfaf1"},
        "vars_dark": {"--green": "#7fb894", "--caramel": "#e08a7a",
                      "--butter": "#e8c877"},
    },
    "diwali": {
        "label": "Diwali", "greeting": "Happy Diwali — diyas lit, coffee warm",
        "effect": "petals", "spotlight": "Masala chai & brownie with ice cream",
        "vars": {"--green": "#5c2e0e", "--green-2": "#7a3f16",
                 "--caramel": "#b8860b", "--butter": "#f2c14e",
                 "--bone": "#f7ecd4", "--paper": "#fdf6e3"},
        "vars_dark": {"--green": "#e0a458", "--caramel": "#f2c14e",
                      "--butter": "#f2c14e"},
    },
    "newyear": {
        "label": "New Year", "greeting": "Happy New Year — first coffee of the year, on us to make it count",
        "effect": "petals", "spotlight": "Taj Spanish Iced Latte",
        "vars": {"--green": "#232946", "--green-2": "#2f3a5f",
                 "--caramel": "#a9761f", "--butter": "#e9c46a",
                 "--bone": "#eef0f4", "--paper": "#f8f9fc"},
        "vars_dark": {"--green": "#9fb4e8", "--caramel": "#e9c46a",
                      "--butter": "#e9c46a"},
    },
    "valentine": {
        "label": "Valentine's", "greeting": "Valentine's at Brew & Bean — corner tables for two",
        "effect": "petals", "spotlight": "Strawberry matcha for two",
        "vars": {"--green": "#6d213c", "--green-2": "#8a2f4f",
                 "--caramel": "#b04a5a", "--butter": "#f3c6c6",
                 "--bone": "#f9ecec", "--paper": "#fdf5f5"},
        "vars_dark": {"--green": "#e59db0", "--caramel": "#f3c6c6",
                      "--butter": "#f3c6c6"},
    },
    "holi": {
        "label": "Holi", "greeting": "Happy Holi — colours outside, calm inside",
        "effect": "petals", "spotlight": "Cold brew tonic & croissant",
        "vars": {"--green": "#1d5c4d", "--green-2": "#27755f",
                 "--caramel": "#c2540a", "--butter": "#f4d35e",
                 "--bone": "#f6f1de", "--paper": "#fdfaf0"},
        "vars_dark": {"--green": "#7fd1b9", "--caramel": "#f0a35e",
                      "--butter": "#f4d35e"},
    },
    "monsoon": {
        "label": "Monsoon", "greeting": "Monsoon mode — rain on the glass, chai on the table",
        "effect": "rain", "spotlight": "Masala chai & grilled sandwich",
        "vars": {"--green": "#274156", "--green-2": "#35566f",
                 "--caramel": "#7d6b57", "--butter": "#cfe3d8",
                 "--bone": "#e9ede6", "--paper": "#f4f6f1"},
        "vars_dark": {"--green": "#93b8cc", "--caramel": "#cfe3d8",
                      "--butter": "#cfe3d8"},
    },
}

ALIASES = {
    "christmas": "christmas", "xmas": "christmas",
    "diwali": "diwali", "deepavali": "diwali",
    "new year": "newyear", "newyear": "newyear",
    "valentine": "valentine", "valentines": "valentine",
    "holi": "holi", "monsoon": "monsoon", "rainy": "monsoon",
}

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"])}

THEME_SCHEMA = """
CREATE TABLE IF NOT EXISTS site_themes (
    id INTEGER PRIMARY KEY,
    pack TEXT NOT NULL,
    prompt TEXT NOT NULL,
    greeting TEXT NOT NULL,
    discount_percent INTEGER,
    category TEXT,
    coupon_code TEXT,
    offer_id INTEGER REFERENCES offers(id),
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- active | expired | off
    created_by TEXT,
    created_at TEXT NOT NULL
);
"""


class ThemeError(ValueError):
    pass


def ensure_theme_schema(conn):
    conn.executescript(THEME_SCHEMA)
    coupons.ensure_coupon_schema(conn)
    conn.commit()


def _parse_dates(text, pack, today=None):
    """Extract '24-26 Dec' / '30 Dec - 2 Jan' / '25 Dec' / ISO / weekend.

    `today` is injectable for deterministic tests. Impossible dates
    (28-30 Feb) raise ThemeError, never an unhandled ValueError.
    Cross-year ranges roll the end into the next year; a range clearly
    in the past (>30 days) is read as next year's festival."""
    low = (text or "").lower()
    today = today or core.today()

    def mk(year, month, day):
        try:
            return date(year, month, day)
        except ValueError:
            raise ThemeError(
                f"That date does not exist ({day} "
                f"{list(MONTHS)[month - 1].title()}). "
                "Please check the dates.")

    def resolve(start, end):
        # End before start in calendar terms = spans New Year.
        if end < start:
            end = mk(end.year + 1, end.month, end.day)
        if end < today - timedelta(days=30):
            start = mk(start.year + 1, start.month, start.day)
            end = mk(end.year + 1, end.month, end.day)
        return start, end

    iso = re.findall(r"(\d{4})-(\d{2})-(\d{2})", low)
    if iso:
        dates = [mk(*map(int, d)) for d in iso[:2]]
        return dates[0], dates[-1]
    m = re.search(
        r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", low)
    if m:
        month = MONTHS[m.group(3)]
        return resolve(mk(today.year, month, int(m.group(1))),
                       mk(today.year, month, int(m.group(2))))
    m = re.search(
        r"(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
        r"(?:\s*(?:-|–|to)\s*(\d{1,2})\s*"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))?", low)
    if m:
        start = mk(today.year, MONTHS[m.group(2)], int(m.group(1)))
        end = (mk(today.year, MONTHS[m.group(4)], int(m.group(3)))
               if m.group(3) else start)
        return resolve(start, end)
    if "weekend" in low:
        wd = today.weekday()  # Mon=0 ... Sat=5, Sun=6
        if wd == 5:
            return today, today + timedelta(days=1)
        if wd == 6:
            return today, today  # this weekend = today, not next week
        start = today + timedelta(days=5 - wd)
        return start, start + timedelta(days=1)
    return today, today + timedelta(days=2)

def parse_theme_prompt(prompt, conn=None, settings=None,
                       spotlight_item_id=None):
    """Parse owner prompt into a theme preview. Never invents a coupon."""
    text = (prompt or "").strip()
    if not text:
        raise ThemeError("Prompt is required, e.g. 'Christmas theme lagao "
                         "24-26 Dec 25% off hot chocolate'.")
    low = text.lower()
    pack = next((v for k, v in ALIASES.items() if k in low), None)
    if not pack:
        raise ThemeError(
            "Could not find a theme pack. Try: " +
            ", ".join(sorted(PACKS)) + ".")
    starts, ends = _parse_dates(text, pack)
    if ends < starts:
        raise ThemeError("End date is before start date.")
    # Coupon Builder v2 rules from prompt (Groq + deterministic).
    items = coupons.menu_items(conn) if conn is not None else [
        {"id": i + 1, "name": m["item"], "category": m["category"]}
        for i, m in enumerate(core.MENU)]
    rules, parser = coupons.parse_prompt_rules(
        text, conn=conn, items=items, settings=settings)
    discount = rules["discount_percent"] if rules else None
    category = None
    if rules:
        category = (", ".join(rules["eligible_categories"])
                    if rules["eligible_type"] == "categories"
                    else "selected dishes"
                    if rules["eligible_type"] == "items" else "everything")
    # Spotlight dish: explicit owner choice > dish named in prompt >
    # pack spotlight when it matches a real menu item.
    spotlight_item = None
    if spotlight_item_id:
        spotlight_item = next((m for m in items
                               if m["id"] == int(spotlight_item_id)), None)
        if not spotlight_item:
            raise ThemeError("Spotlight dish not found.")
    if not spotlight_item and rules and rules["eligible_item_ids"]:
        spotlight_item = next((m for m in items
                               if m["id"] == rules["eligible_item_ids"][0]),
                              None)
    if not spotlight_item:
        pack_spot = PACKS[pack]["spotlight"].lower()
        spotlight_item = next((m for m in items
                               if m["name"].lower() in pack_spot), None)
    meta = PACKS[pack]
    return {
        "pack": pack, "label": meta["label"], "greeting": meta["greeting"],
        "effect": meta["effect"], "spotlight": meta["spotlight"],
        "vars": meta["vars"], "vars_dark": meta["vars_dark"],
        "discount_percent": discount, "category": category,
        "coupon_rules": rules, "terms": rules["terms"] if rules else "",
        "parser": parser,
        "spotlight_item_id": spotlight_item["id"] if spotlight_item else None,
        "spotlight_dish": ({"id": spotlight_item["id"],
                            "name": spotlight_item["name"]}
                           if spotlight_item else None),
        "starts_on": starts.isoformat(), "ends_on": ends.isoformat(),
        "prompt": text,
        "needs_coupon_code": True,
        "note": "Preview only. Enter your own coupon code to activate — "
                "the system never invents one.",
    }


def activate_theme(conn, prompt, coupon_code, created_by="owner",
                   rules_override=None, spotlight_item_id=None,
                   settings=None):
    """Activate a theme + publish its offer. Owner coupon code mandatory."""
    code = core._require_owner_coupon(coupon_code)  # raises CouponRequiredError
    ensure_theme_schema(conn)
    parsed = parse_theme_prompt(prompt, conn=conn, settings=settings,
                                spotlight_item_id=spotlight_item_id)
    if conn.execute("SELECT 1 FROM offers WHERE coupon_code = ?",
                    (code,)).fetchone():
        raise ThemeError(f"Coupon code {code} already exists. Choose another.")
    offer_id = None
    rules = None
    if rules_override or parsed.get("coupon_rules"):
        base = dict(parsed.get("coupon_rules") or {})
        if rules_override:
            rules = coupons.normalize_rules({**base, **rules_override},
                                            conn=conn)
        else:
            if base.get("needs_full_discount_confirm"):
                raise ThemeError(
                    "Full discount makes eligible items free. Confirm it "
                    "in the coupon builder before activating.")
            rules = coupons.normalize_rules(base, conn=conn)
        offer_id = coupons.insert_offer(
            conn, f"{parsed['label']}: {rules['terms']}", code, rules,
            "public", parsed["starts_on"], parsed["ends_on"], 1,
            banner_prompt=prompt)
    conn.execute("UPDATE site_themes SET status='off' WHERE status='active'")
    cur = conn.execute(
        """INSERT INTO site_themes
           (pack, prompt, greeting, discount_percent, category, coupon_code,
            offer_id, starts_on, ends_on, status, created_by, created_at,
            spotlight_item_id, coupon_rules)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)""",
        (parsed["pack"], prompt, parsed["greeting"],
         rules["discount_percent"] if rules else None,
         parsed["category"], code, offer_id,
         parsed["starts_on"], parsed["ends_on"], created_by, core._now(),
         parsed.get("spotlight_item_id"),
         __import__("json").dumps(rules or {})))
    conn.commit()
    return {"id": cur.lastrowid, "coupon_code": code, "offer_id": offer_id,
            **{k: parsed[k] for k in
               ("pack", "label", "greeting", "effect", "spotlight",
                "discount_percent", "category", "starts_on", "ends_on")},
            "terms": rules["terms"] if rules else "",
            "coupon_rules": rules,
            "spotlight_item_id": parsed.get("spotlight_item_id"),
            "spotlight_dish": parsed.get("spotlight_dish"),
            "message": f"{parsed['label']} theme active "
                       f"{parsed['starts_on']} to {parsed['ends_on']}, "
                       "then it auto-reverts."}


def deactivate_theme(conn):
    conn.execute("UPDATE site_themes SET status='off' WHERE status='active'")
    conn.commit()
    return {"ok": True, "theme": None}


def active_theme(conn, on=None):
    """Current theme or None. Auto-revert: past end date -> expired (IST)."""
    on = on or core.today()
    row = conn.execute(
        "SELECT * FROM site_themes WHERE status='active' "
        "ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    if date.fromisoformat(row["ends_on"]) < on:
        conn.execute("UPDATE site_themes SET status='expired' WHERE id = ?",
                     (row["id"],))
        conn.commit()
        return None
    if date.fromisoformat(row["starts_on"]) > on:
        return None  # scheduled, not live yet
    meta = PACKS[row["pack"]]
    ensure_theme_schema(conn)
    row = conn.execute("SELECT * FROM site_themes WHERE id=?",
                       (row["id"],)).fetchone()
    spotlight_dish = None
    sid = row["spotlight_item_id"] if "spotlight_item_id" in row.keys() else None
    if sid:
        item = conn.execute("SELECT * FROM menu_items WHERE id=?",
                            (sid,)).fetchone()
        if item:
            eff = coupons.effective_item(conn, dict(item))
            import orders as _orders
            eff["img"] = _orders.photo_cdn_url(eff.get("img"))
            eff["price_rupees"] = eff["price_paise"] / 100
            eff["original_price_rupees"] = eff["original_price_paise"] / 100
            spotlight_dish = eff
    rules = {}
    try:
        rules = __import__("json").loads(row["coupon_rules"] or "{}")
    except Exception:
        rules = {}
    return {
        "pack": row["pack"], "label": meta["label"],
        "greeting": row["greeting"], "effect": meta["effect"],
        "spotlight": (spotlight_dish["name"] if spotlight_dish
                      else meta["spotlight"]),
        "spotlight_dish": spotlight_dish,
        "coupon_rules": rules or None,
        "terms": rules.get("terms", "") if rules else "",
        "vars": meta["vars"], "vars_dark": meta["vars_dark"],
        "discount_percent": row["discount_percent"],
        "category": row["category"], "coupon_code": row["coupon_code"],
        "starts_on": row["starts_on"], "ends_on": row["ends_on"],
    }


def list_themes(conn, limit=30):
    ensure_theme_schema(conn)
    rows = conn.execute(
        "SELECT * FROM site_themes ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 100)),)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["label"] = PACKS[r["pack"]]["label"]
        out.append(d)
    return out


def delete_theme(conn, theme_id, staff_username="owner",
                 staff_role="owner"):
    """Soft-delete theme. Deleting the active theme reverts site to
    normal immediately. Coupon/offer history remains."""
    ensure_theme_schema(conn)
    row = conn.execute("SELECT * FROM site_themes WHERE id=?",
                       (theme_id,)).fetchone()
    if not row:
        raise ThemeError("Theme not found.")
    if row["status"] == "deleted":
        raise ThemeError("Theme already deleted.")
    was_active = row["status"] == "active"
    conn.execute("UPDATE site_themes SET status='deleted' WHERE id=?",
                 (theme_id,))
    audit_id = coupons.audit(
        conn, "theme", theme_id,
        f"{PACKS[row['pack']]['label']} {row['starts_on']}..{row['ends_on']}",
        "deleted", staff_username, staff_role, f"was {row['status']}")
    conn.commit()
    return {"ok": True, "id": theme_id, "status": "deleted",
            "was_active": was_active, "audit_id": audit_id,
            "message": ("Theme deleted — website reverted to normal."
                        if was_active else "Theme deleted.")}


def pause_theme(conn, theme_id, staff_username="owner", staff_role="owner"):
    ensure_theme_schema(conn)
    row = conn.execute("SELECT * FROM site_themes WHERE id=?",
                       (theme_id,)).fetchone()
    if not row or row["status"] == "deleted":
        raise ThemeError("Theme not found or deleted.")
    conn.execute("UPDATE site_themes SET status='off' WHERE id=?",
                 (theme_id,))
    audit_id = coupons.audit(conn, "theme", theme_id, row["pack"],
                             "paused", staff_username, staff_role)
    conn.commit()
    return {"ok": True, "id": theme_id, "status": "off",
            "audit_id": audit_id}


def resume_theme(conn, theme_id, staff_username="owner", staff_role="owner"):
    ensure_theme_schema(conn)
    row = conn.execute("SELECT * FROM site_themes WHERE id=?",
                       (theme_id,)).fetchone()
    if not row or row["status"] == "deleted":
        raise ThemeError("Theme not found or deleted.")
    if row["ends_on"] < core.today().isoformat():
        raise ThemeError("Theme dates have passed — activate a new theme.")
    conn.execute("UPDATE site_themes SET status='off' WHERE status='active'")
    conn.execute("UPDATE site_themes SET status='active' WHERE id=?",
                 (theme_id,))
    audit_id = coupons.audit(conn, "theme", theme_id, row["pack"],
                             "resumed", staff_username, staff_role)
    conn.commit()
    return {"ok": True, "id": theme_id, "status": "active",
            "audit_id": audit_id}
