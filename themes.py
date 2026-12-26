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
    conn.commit()


def _parse_dates(text, pack):
    """Extract '24-26 Dec' / '24 Dec to 26 Dec' / '25 Dec' / ISO dates.
    Defaults: festival-ish window starting today for 3 days."""
    low = text.lower()
    today = core.today()
    iso = re.findall(r"(\d{4})-(\d{2})-(\d{2})", low)
    if len(iso) >= 2:
        return (date(*map(int, iso[0])), date(*map(int, iso[1])))
    if len(iso) == 1:
        d = date(*map(int, iso[0]))
        return d, d
    m = re.search(
        r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", low)
    if m:
        month = MONTHS[m.group(3)]
        year = today.year
        start = date(year, month, int(m.group(1)))
        end = date(year, month, int(m.group(2)))
        if end < today - timedelta(days=30):  # clearly next year's festival
            start = start.replace(year=year + 1)
            end = end.replace(year=year + 1)
        return start, end
    m = re.search(
        r"(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
        r"(?:\s*(?:-|–|to)\s*(\d{1,2})\s*"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))?", low)
    if m:
        start = date(today.year, MONTHS[m.group(2)], int(m.group(1)))
        if m.group(3):
            end = date(today.year, MONTHS[m.group(4)], int(m.group(3)))
        else:
            end = start
        if end < today - timedelta(days=30):
            start = start.replace(year=start.year + 1)
            end = end.replace(year=end.year + 1)
        return start, end
    if "weekend" in low:
        offset = (5 - today.weekday()) % 7
        start = today + timedelta(days=offset)
        return start, start + timedelta(days=1)
    return today, today + timedelta(days=2)


def parse_theme_prompt(prompt):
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
    discount, category = None, None
    m = re.search(r"(\d{1,2})\s*(?:%|percent)", low)
    if m:
        discount = int(m.group(1))
        if not 1 <= discount <= 90:
            raise ThemeError("Discount must be between 1 and 90%.")
        # Category: words after 'off', else fall back to core parser rules.
        m2 = re.search(r"off\s+(?:on\s+)?([a-z][a-z ]{2,30})", low)
        category = (m2.group(1).strip() if m2 else "everything")
        category = re.sub(r"\b(theme|lagao|please|only)\b.*$", "", category).strip()
        if "hot chocolate" in low:
            category = "coffee"
        elif "coffee" in category:
            category = "all coffees"
    meta = PACKS[pack]
    return {
        "pack": pack, "label": meta["label"], "greeting": meta["greeting"],
        "effect": meta["effect"], "spotlight": meta["spotlight"],
        "vars": meta["vars"], "vars_dark": meta["vars_dark"],
        "discount_percent": discount, "category": category,
        "starts_on": starts.isoformat(), "ends_on": ends.isoformat(),
        "prompt": text,
        "needs_coupon_code": True,
        "note": "Preview only. Enter your own coupon code to activate — "
                "the system never invents one.",
    }


def activate_theme(conn, prompt, coupon_code, created_by="owner"):
    """Activate a theme + publish its offer. Owner coupon code mandatory."""
    code = core._require_owner_coupon(coupon_code)  # raises CouponRequiredError
    parsed = parse_theme_prompt(prompt)
    if conn.execute("SELECT 1 FROM offers WHERE coupon_code = ?",
                    (code,)).fetchone():
        raise ThemeError(f"Coupon code {code} already exists. Choose another.")
    offer_id = None
    if parsed["discount_percent"]:
        cur = conn.execute(
            """INSERT INTO offers
               (title, discount_percent, category, coupon_code, audience, status,
                starts_on, ends_on, per_customer_limit, banner_prompt, created_at)
               VALUES (?, ?, ?, ?, 'public', 'published', ?, ?, 1, ?, ?)""",
            (f"{parsed['label']}: {parsed['discount_percent']}% OFF — "
             f"{(parsed['category'] or 'everything').title()}",
             parsed["discount_percent"], parsed["category"] or "everything",
             code, parsed["starts_on"], parsed["ends_on"], prompt, core._now()))
        offer_id = cur.lastrowid
    conn.execute("UPDATE site_themes SET status='off' WHERE status='active'")
    cur = conn.execute(
        """INSERT INTO site_themes
           (pack, prompt, greeting, discount_percent, category, coupon_code,
            offer_id, starts_on, ends_on, status, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)""",
        (parsed["pack"], prompt, parsed["greeting"],
         parsed["discount_percent"], parsed["category"], code, offer_id,
         parsed["starts_on"], parsed["ends_on"], created_by, core._now()))
    conn.commit()
    return {"id": cur.lastrowid, "coupon_code": code, "offer_id": offer_id,
            **{k: parsed[k] for k in
               ("pack", "label", "greeting", "effect", "spotlight",
                "discount_percent", "category", "starts_on", "ends_on")},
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
    return {
        "pack": row["pack"], "label": meta["label"],
        "greeting": row["greeting"], "effect": meta["effect"],
        "spotlight": meta["spotlight"],
        "vars": meta["vars"], "vars_dark": meta["vars_dark"],
        "discount_percent": row["discount_percent"],
        "category": row["category"], "coupon_code": row["coupon_code"],
        "starts_on": row["starts_on"], "ends_on": row["ends_on"],
    }
