"""Coupon Builder v2 + dish highlight / dish price offers.

One rules engine for every owner coupon surface (manual builder, AI
banner, festival theme, dead-hours, inactive campaign):

- valid on: all items / selected categories / selected dishes
- discount: percent | flat rupees | full (100% of eligible items)
- minimum order value, maximum discount cap ("up to ₹X")
- dates + per-customer / total limits live on the offer row (existing)

Owner-only coupon code rule is absolute: this module never invents a
code. AI prompt parsing (Groq when configured, deterministic fallback)
only extracts discount rules; the owner edits them in preview and types
the code himself. Welcome coupon is separate and unchanged.

Dish highlight: one primary highlighted dish at a time (queue by date /
priority), owner badge text, homepage + menu + QR menu placement.
Dish offer: direct price override (strike-through) with audit; coupon
applies after the offer price.
"""
import json
import re
from datetime import date, timedelta

import core

DISCOUNT_TYPES = ("percent", "flat", "full")
ELIGIBLE_TYPES = ("all", "categories", "items")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dish_highlights (
    id INTEGER PRIMARY KEY,
    menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
    badge_text TEXT NOT NULL DEFAULT 'Owner''s pick',
    priority INTEGER NOT NULL DEFAULT 0,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- active | off
    source TEXT NOT NULL DEFAULT 'manual',  -- manual | prompt | theme
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dish_offers (
    id INTEGER PRIMARY KEY,
    menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
    offer_price_paise INTEGER NOT NULL,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- active | off
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dish_offer_audit (
    id INTEGER PRIMARY KEY,
    dish_offer_id INTEGER REFERENCES dish_offers(id),
    menu_item_id INTEGER NOT NULL,
    action TEXT NOT NULL,  -- created | turned_off
    old_price_paise INTEGER,
    new_price_paise INTEGER,
    staff_username TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_highlights_dates
    ON dish_highlights(status, starts_on, ends_on, priority);
CREATE TABLE IF NOT EXISTS owner_audit (
    id INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL,  -- coupon | banner | theme | highlight | dish_offer
    entity_id INTEGER,
    entity_label TEXT,
    action TEXT NOT NULL,  -- deleted | paused | resumed | edited | created
    staff_username TEXT,
    staff_role TEXT,
    detail TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_owner_audit_created
    ON owner_audit(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_dish_offers_dates
    ON dish_offers(status, starts_on, ends_on);
"""

OFFER_COLUMNS = [
    ("discount_type", "TEXT NOT NULL DEFAULT 'percent'"),
    ("discount_value_paise", "INTEGER NOT NULL DEFAULT 0"),
    ("min_order_paise", "INTEGER NOT NULL DEFAULT 0"),
    ("max_discount_paise", "INTEGER"),
    ("eligible_type", "TEXT NOT NULL DEFAULT 'all'"),
    ("eligible_categories", "TEXT NOT NULL DEFAULT '[]'"),
    ("eligible_item_ids", "TEXT NOT NULL DEFAULT '[]'"),
    ("terms", "TEXT NOT NULL DEFAULT ''"),
    ("total_redemption_limit", "INTEGER"),
]


class CouponRuleError(ValueError):
    pass


def _add_columns(conn, table, columns):
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    if not cols:
        return
    for col, ddl in columns:
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def ensure_coupon_schema(conn):
    """Additive migrations; safe on every startup / fresh DB."""
    _add_columns(conn, "offers", OFFER_COLUMNS)
    _add_columns(conn, "order_items", [
        ("discount_paise", "INTEGER NOT NULL DEFAULT 0"),
        ("list_price_paise_snapshot", "INTEGER"),
    ])
    _add_columns(conn, "banner_templates", [
        ("coupon_rules", "TEXT NOT NULL DEFAULT '{}'"),
    ])
    _add_columns(conn, "site_themes", [
        ("spotlight_item_id", "INTEGER"),
        ("coupon_rules", "TEXT NOT NULL DEFAULT '{}'"),
    ])
    # Menu table may not exist yet on core-only paths; create + seed it so
    # dish selection/highlights always resolve. orders.ensure_order_schema
    # later adds tables/sessions and INSERT OR IGNOREs the same menu.
    conn.execute("""CREATE TABLE IF NOT EXISTS menu_items (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL, description TEXT,
        price_paise INTEGER NOT NULL, veg INTEGER NOT NULL DEFAULT 1,
        tag TEXT DEFAULT '', img TEXT,
        prep_time_min INTEGER NOT NULL DEFAULT 5,
        available INTEGER NOT NULL DEFAULT 1)""")
    for m in core.MENU:
        conn.execute(
            """INSERT OR IGNORE INTO menu_items
               (name, category, description, price_paise, veg, tag, img)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (m["item"], m["category"], m["desc"], int(m["price"]) * 100,
             1 if m["veg"] else 0, m.get("tag", ""), m.get("img")))
    conn.executescript(SCHEMA)
    conn.commit()


def rupees(paise):
    v = int(paise or 0)
    return f"₹{v // 100}" if v % 100 == 0 else f"₹{v / 100:.2f}"


def _money_paise(data, key_rupees, key_paise):
    if data.get(key_paise) is not None:
        return int(data[key_paise])
    if data.get(key_rupees) is not None and str(data[key_rupees]) != "":
        return round(float(data[key_rupees]) * 100)
    return None


def menu_items(conn):
    ensure_coupon_schema(conn)
    try:
        rows = conn.execute(
            "SELECT * FROM menu_items ORDER BY category, name").fetchall()
    except Exception:
        return []
    return [dict(r) for r in rows]


def normalize_rules(data, conn=None, require_discount=True):
    """Validate owner-entered / parsed coupon rules into canonical dict.
    Accepts rupees or paise keys. Raises CouponRuleError with clear copy."""
    data = dict(data or {})
    # Nested form: {"coupon_rules": {...}} or {"rules": {...}}
    for key in ("coupon_rules", "rules"):
        if isinstance(data.get(key), dict):
            merged = dict(data[key])
            merged.update({k: v for k, v in data.items() if k != key})
            data = merged
            break
    dtype = str(data.get("discount_type") or "").strip().lower()
    percent = data.get("discount_percent")
    flat_paise = _money_paise(data, "discount_flat_rupees",
                              "discount_value_paise")
    if data.get("full_discount") or dtype == "full" or percent == 100:
        dtype = "full"
    elif dtype == "flat" or (flat_paise and percent is None):
        dtype = "flat"
    elif dtype in ("percent", "") and percent is not None:
        dtype = "percent"
    elif not dtype:
        dtype = "percent" if percent is not None else None
    if require_discount and not dtype:
        raise CouponRuleError(
            "Choose a discount: percent, flat ₹ amount, or full discount.")
    if dtype and dtype not in DISCOUNT_TYPES:
        raise CouponRuleError("Discount type must be percent, flat or full.")
    percent = int(percent) if percent is not None else None
    if dtype == "percent":
        if percent is None or not 1 <= percent <= 99:
            raise CouponRuleError(
                "Percent discount must be 1–99% (use Full discount for 100%).")
    if dtype == "full":
        percent = 100
        if data.get("confirm_full_discount") is not True and \
                data.get("_parsed") is not True:
            raise CouponRuleError(
                "Full discount makes eligible items free. Tick the "
                "confirmation to publish it.")
    if dtype == "flat":
        if not flat_paise or flat_paise <= 0:
            raise CouponRuleError("Enter a flat discount amount in ₹.")
        percent = 0
    min_order = _money_paise(data, "min_order_rupees", "min_order_paise") or 0
    if min_order < 0:
        raise CouponRuleError("Minimum order value cannot be negative.")
    max_discount = _money_paise(data, "max_discount_rupees",
                                "max_discount_paise")
    if max_discount is not None and max_discount <= 0:
        max_discount = None  # blank/0 = uncapped
    eligible_type = str(data.get("eligible_type") or "").strip().lower()
    categories = data.get("eligible_categories") or []
    item_ids = data.get("eligible_item_ids") or []
    if isinstance(categories, str):
        categories = [c.strip() for c in categories.split(",") if c.strip()]
    if isinstance(item_ids, str):
        item_ids = [x.strip() for x in item_ids.split(",") if x.strip()]
    # Item names (from prompt parsing) resolve to ids when conn available.
    names = data.get("eligible_item_names") or []
    if names and conn is not None:
        by_name = {m["name"].lower(): m["id"] for m in menu_items(conn)}
        for n in names:
            if str(n).lower() in by_name:
                item_ids.append(by_name[str(n).lower()])
    item_ids = sorted({int(x) for x in item_ids})
    categories = sorted({str(c).strip() for c in categories if str(c).strip()})
    if not eligible_type:
        eligible_type = ("items" if item_ids else
                         "categories" if categories else "all")
    if eligible_type not in ELIGIBLE_TYPES:
        raise CouponRuleError(
            "Valid-on must be all items, categories, or selected dishes.")
    if eligible_type == "items" and not item_ids:
        raise CouponRuleError("Select at least one dish for this coupon.")
    if eligible_type == "categories" and not categories:
        raise CouponRuleError("Select at least one category for this coupon.")
    if eligible_type == "all":
        categories, item_ids = [], []
    if conn is not None and item_ids:
        valid = {m["id"] for m in menu_items(conn)}
        bad = [i for i in item_ids if i not in valid]
        if bad:
            raise CouponRuleError(f"Unknown menu item id(s): {bad}.")
    rules = {
        "discount_type": dtype,
        "discount_percent": percent or 0,
        "discount_value_paise": int(flat_paise or 0) if dtype == "flat" else 0,
        "min_order_paise": int(min_order),
        "max_discount_paise": int(max_discount) if max_discount else None,
        "eligible_type": eligible_type,
        "eligible_categories": categories,
        "eligible_item_ids": item_ids,
    }
    rules["terms"] = terms_text(rules, conn=conn)
    return rules


def terms_text(rules, conn=None, item_names=None):
    """Customer-facing terms, e.g.
    '10% off Taj Spanish Iced Latte · min ₹499 · up to ₹150'."""
    if not rules or not rules.get("discount_type"):
        return ""
    dtype = rules["discount_type"]
    if dtype == "full":
        head = "Full discount (free)"
    elif dtype == "flat":
        head = f"{rupees(rules.get('discount_value_paise'))} off"
    else:
        head = f"{rules.get('discount_percent')}% off"
    etype = rules.get("eligible_type") or "all"
    if etype == "items":
        names = item_names
        if names is None and conn is not None:
            by_id = {m["id"]: m["name"] for m in menu_items(conn)}
            names = [by_id[i] for i in rules.get("eligible_item_ids") or []
                     if i in by_id]
        scope = ", ".join(names or []) or "selected dishes"
    elif etype == "categories":
        scope = ", ".join(rules.get("eligible_categories") or []) \
            or "selected categories"
    else:
        scope = "all items"
    parts = [f"{head} {scope}"]
    if rules.get("min_order_paise"):
        parts.append(f"min order {rupees(rules['min_order_paise'])}")
    if rules.get("max_discount_paise"):
        parts.append(f"up to {rupees(rules['max_discount_paise'])}")
    return " · ".join(parts)


def rules_from_offer(offer):
    keys = offer.keys() if hasattr(offer, "keys") else offer
    def get(k, default=None):
        try:
            return offer[k] if k in keys else default
        except Exception:
            return default
    def jload(v):
        try:
            return json.loads(v or "[]")
        except Exception:
            return []
    rules = {
        "discount_type": get("discount_type") or "percent",
        "discount_percent": get("discount_percent") or 0,
        "discount_value_paise": get("discount_value_paise") or 0,
        "min_order_paise": get("min_order_paise") or 0,
        "max_discount_paise": get("max_discount_paise"),
        "eligible_type": get("eligible_type") or "all",
        "eligible_categories": jload(get("eligible_categories")),
        "eligible_item_ids": jload(get("eligible_item_ids")),
        "terms": get("terms") or "",
    }
    # Legacy offers: category text carried eligibility ("all coffees").
    if rules["eligible_type"] == "all" and not rules["terms"]:
        cat = (get("category") or "everything").lower()
        if cat not in ("everything", "entire menu", "all items", ""):
            rules["legacy_category"] = cat
    if not rules["terms"]:
        rules["terms"] = terms_text(rules)
        if rules.get("legacy_category"):
            # Legacy eligibility lives in category text; terms must not
            # claim "all items" for e.g. WEEKEND20 (coffees only).
            rules["terms"] = rules["terms"].replace(
                "all items", rules["legacy_category"])
    return rules


def _item_get(item, key, default=None):
    try:
        return item[key]
    except Exception:
        return getattr(item, key, default)


def line_is_eligible(rules, item):
    etype = rules.get("eligible_type") or "all"
    if etype == "items":
        return _item_get(item, "id") in set(rules.get("eligible_item_ids") or [])
    if etype == "categories":
        cats = {c.lower() for c in rules.get("eligible_categories") or []}
        return (_item_get(item, "category") or "").lower() in cats
    legacy = rules.get("legacy_category")
    if legacy:
        name = (_item_get(item, "name") or "").lower()
        category = (_item_get(item, "category") or "").lower()
        if "coffee" in legacy:
            return category in ("coffee", "cold & matcha") or (
                category == "signature" and "cheesecake" not in name)
        if "pasta" in legacy:
            return "pasta" in name
        if "dessert" in legacy:
            return category == "bakes & desserts" or "cheesecake" in name
        if "breakfast" in legacy:
            return name in ("butter croissant", "avocado toast",
                            "grilled sandwich", "masala chai", "cappuccino")
        return legacy in category or legacy in name
    return True


def compute_discount(rules, line_items, subtotal_paise=None):
    """line_items: [(item_dict_or_row, qty, ...)] with effective
    price_paise. Returns (discount, allocations, eligible_subtotal).
    Allocations align with line_items and sum exactly to discount."""
    lines = [(i, q) for i, q, *_ in line_items]
    subtotal = subtotal_paise if subtotal_paise is not None else sum(
        _item_get(i, "price_paise") * q for i, q in lines)
    min_order = int(rules.get("min_order_paise") or 0)
    if min_order and subtotal < min_order:
        raise CouponRuleError(
            f"This coupon needs a minimum order of {rupees(min_order)} "
            f"(your order is {rupees(subtotal)}). Add "
            f"{rupees(min_order - subtotal)} more to use it.")
    eligible = [(_item_get(i, "price_paise") * q
                 if line_is_eligible(rules, i) else 0) for i, q in lines]
    eligible_subtotal = sum(eligible)
    if eligible_subtotal <= 0:
        raise CouponRuleError("This coupon does not apply to these items.")
    dtype = rules.get("discount_type") or "percent"
    if dtype == "full":
        discount = eligible_subtotal
    elif dtype == "flat":
        discount = min(int(rules.get("discount_value_paise") or 0),
                       eligible_subtotal)
    else:
        discount = round(eligible_subtotal *
                         int(rules.get("discount_percent") or 0) / 100)
    cap = rules.get("max_discount_paise")
    if cap:
        discount = min(discount, int(cap))
    discount = max(0, min(discount, eligible_subtotal, subtotal))
    # Item-level allocation, proportional, exact paise (largest remainder).
    allocations = [0] * len(lines)
    if discount and eligible_subtotal:
        raw = [discount * e / eligible_subtotal for e in eligible]
        allocations = [int(x) for x in raw]
        remainder = discount - sum(allocations)
        order = sorted(range(len(lines)),
                       key=lambda i: raw[i] - allocations[i], reverse=True)
        for i in order[:remainder]:
            allocations[i] += 1
    return discount, allocations, eligible_subtotal


def insert_offer(conn, title, coupon_code, rules, audience, starts_on,
                 ends_on, per_customer_limit=1, total_redemption_limit=None,
                 banner_prompt=None, category=None):
    """Insert offer row with v2 rules. Code must already be owner-validated."""
    ensure_coupon_schema(conn)
    if category is None:
        if rules["eligible_type"] == "categories":
            category = ", ".join(rules["eligible_categories"])
        elif rules["eligible_type"] == "items":
            category = "selected dishes"
        else:
            category = "everything"
    cur = conn.execute(
        """INSERT INTO offers
           (title, discount_percent, category, coupon_code, audience, status,
            starts_on, ends_on, per_customer_limit, total_redemption_limit,
            banner_prompt, created_at, discount_type, discount_value_paise,
            min_order_paise, max_discount_paise, eligible_type,
            eligible_categories, eligible_item_ids, terms)
           VALUES (?, ?, ?, ?, ?, 'published', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   ?, ?, ?)""",
        (title, int(rules.get("discount_percent") or 0), category,
         coupon_code, audience, starts_on, ends_on,
         int(per_customer_limit or 1),
         int(total_redemption_limit) if total_redemption_limit else None,
         banner_prompt, core._now(), rules["discount_type"],
         int(rules.get("discount_value_paise") or 0),
         int(rules.get("min_order_paise") or 0),
         rules.get("max_discount_paise"), rules["eligible_type"],
         json.dumps(rules.get("eligible_categories") or []),
         json.dumps(rules.get("eligible_item_ids") or []),
         rules.get("terms") or terms_text(rules, conn=conn)))
    return cur.lastrowid


def update_offer_rules(conn, offer_id, title, rules, starts_on, ends_on,
                       per_customer_limit=1, total_redemption_limit=None,
                       banner_prompt=None, category=None):
    ensure_coupon_schema(conn)
    category = category or ("selected dishes" if rules["eligible_type"] == "items"
                else ", ".join(rules["eligible_categories"])
                if rules["eligible_type"] == "categories" else "everything")
    conn.execute(
        """UPDATE offers SET title=?, discount_percent=?, category=?,
           status='published', starts_on=?, ends_on=?, per_customer_limit=?,
           total_redemption_limit=?, banner_prompt=?, discount_type=?,
           discount_value_paise=?, min_order_paise=?, max_discount_paise=?,
           eligible_type=?, eligible_categories=?, eligible_item_ids=?,
           terms=? WHERE id=?""",
        (title, int(rules.get("discount_percent") or 0), category,
         starts_on, ends_on, int(per_customer_limit or 1),
         int(total_redemption_limit) if total_redemption_limit else None,
         banner_prompt, rules["discount_type"],
         int(rules.get("discount_value_paise") or 0),
         int(rules.get("min_order_paise") or 0),
         rules.get("max_discount_paise"), rules["eligible_type"],
         json.dumps(rules.get("eligible_categories") or []),
         json.dumps(rules.get("eligible_item_ids") or []),
         rules.get("terms") or terms_text(rules, conn=conn), offer_id))


def create_manual_coupon(conn, data, created_by="owner"):
    """Manual Coupon Builder form. Owner code mandatory."""
    ensure_coupon_schema(conn)
    code = core._require_owner_coupon(data.get("coupon_code"))
    if conn.execute("SELECT 1 FROM offers WHERE coupon_code=?",
                    (code,)).fetchone():
        raise CouponRuleError(f"Coupon code {code} already exists. Choose another.")
    rules = normalize_rules(data, conn=conn)
    starts = data.get("starts_on") or core.today().isoformat()
    ends = data.get("ends_on") or (
        core.today() + timedelta(days=6)).isoformat()
    if ends < starts:
        raise CouponRuleError("End date is before start date.")
    title = (data.get("title") or "").strip() or rules["terms"]
    offer_id = insert_offer(
        conn, title, code, rules, data.get("audience") or "public",
        starts, ends, data.get("per_customer_limit", 1),
        data.get("total_redemption_limit"), banner_prompt=data.get("prompt"))
    conn.commit()
    return {"id": offer_id, "coupon_code": code, "title": title,
            "starts_on": starts, "ends_on": ends, **rules}


def list_offers_admin(conn):
    ensure_coupon_schema(conn)
    rows = conn.execute("SELECT * FROM offers ORDER BY id DESC LIMIT 50").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.update(rules_from_offer(r))
        d["live_status"] = core.offer_status(r)
        out.append(d)
    return out


# ------------------------------------------------------------ prompt parsing
def _find_dishes(text_low, items):
    found = []
    for m in sorted(items, key=lambda x: -len(x["name"])):
        if m["name"].lower() in text_low:
            found.append(m)
    return found


def parse_rules_deterministic(prompt, items):
    """Rule-based extraction. Never extracts/invents a coupon code."""
    text = (prompt or "").strip()
    low = text.lower()
    data = {"_parsed": True}
    if re.search(r"\bfull discount\b|\b100\s*%|\bfree\b.*\b(off|discount)\b|"
                 r"\bon the house\b", low):
        data.update(discount_type="full", discount_percent=100,
                    confirm_full_discount=True)
    else:
        m = re.search(r"(\d{1,3})\s*(?:%|percent)", low)
        if m:
            data.update(discount_type="percent",
                        discount_percent=int(m.group(1)))
        else:
            m = re.search(r"(?:₹|rs\.?|rupees?)\s*(\d[\d,]*)\s*(?:off|discount)",
                          low) or re.search(
                r"\bflat\s*(?:₹|rs\.?)?\s*(\d[\d,]*)", low)
            if m:
                data.update(discount_type="flat",
                            discount_value_paise=int(m.group(1).replace(",", "")) * 100)
    m = re.search(r"min(?:imum)?\s*(?:order)?\s*(?:value\s*)?(?:of\s*)?"
                  r"(?:₹|rs\.?)?\s*(\d[\d,]*)", low)
    if m:
        data["min_order_paise"] = int(m.group(1).replace(",", "")) * 100
    m = re.search(r"(?:max(?:imum)?\s*discount|up\s*to|cap(?:ped)?\s*(?:at)?)"
                  r"\s*(?:₹|rs\.?)?\s*(\d[\d,]*)", low)
    if m:
        data["max_discount_paise"] = int(m.group(1).replace(",", "")) * 100
    dishes = _find_dishes(low, items)
    if dishes:
        data.update(eligible_type="items",
                    eligible_item_ids=[d["id"] for d in dishes],
                    eligible_item_names=[d["name"] for d in dishes])
    else:
        cats = sorted({m["category"] for m in items})
        # Friendly aliases first ("all coffees" is broader than Coffee).
        matched = []
        if re.search(r"\bcoffees?\b", low):
            matched = [c for c in cats if c in ("Coffee", "Cold & Matcha",
                                                "Signature")]
        elif re.search(r"\bdesserts?\b|\bbakes?\b", low):
            matched = [c for c in cats if c == "Bakes & Desserts"]
        if not matched:
            matched = [c for c in cats
                       if re.search(r"\b" + re.escape(c.lower()) + r"\b", low)]
        if matched:
            data.update(eligible_type="categories",
                        eligible_categories=matched)
    return data


def parse_prompt_rules(prompt, conn=None, items=None, settings=None):
    """Groq parse when configured + deterministic fallback/merge.
    Returns (rules_or_None, parser_label). Rules are preview-only: the
    owner edits + confirms (incl. full-discount safety) before publish,
    and always types the coupon code himself."""
    items = items if items is not None else (
        menu_items(conn) if conn is not None else [])
    det = parse_rules_deterministic(prompt, items)
    merged = dict(det)
    parser = "rules"
    if settings and settings.get("groq_api_key"):
        try:
            import ai_providers
            names = [m["name"] for m in items]
            cats = sorted({m["category"] for m in items})
            system = (
                "Extract cafe coupon rules from the owner prompt. Reply JSON "
                "only with keys: discount_type (percent|flat|full|null), "
                "discount_percent (int|null), discount_flat_rupees "
                "(int|null), min_order_rupees (int|null), "
                "max_discount_rupees (int|null), eligible_item_names "
                "(array, exact names from list), eligible_categories "
                "(array, exact from list). Never invent a coupon code. "
                f"Dishes: {names}. Categories: {cats}.")
            got = ai_providers.groq_chat_json(
                settings, system, f"Owner prompt: {str(prompt)[:400]}")
            g = {"_parsed": True}
            if got.get("discount_type") in DISCOUNT_TYPES:
                g["discount_type"] = got["discount_type"]
            if isinstance(got.get("discount_percent"), (int, float)):
                g["discount_percent"] = int(got["discount_percent"])
            if isinstance(got.get("discount_flat_rupees"), (int, float)):
                g["discount_value_paise"] = int(got["discount_flat_rupees"]) * 100
            if isinstance(got.get("min_order_rupees"), (int, float)):
                g["min_order_paise"] = int(got["min_order_rupees"]) * 100
            if isinstance(got.get("max_discount_rupees"), (int, float)):
                g["max_discount_paise"] = int(got["max_discount_rupees"]) * 100
            valid_names = {m["name"] for m in items}
            gnames = [n for n in (got.get("eligible_item_names") or [])
                      if n in valid_names]
            if gnames:
                g.update(eligible_type="items", eligible_item_names=gnames)
            valid_cats = set(cats)
            gcats = [c for c in (got.get("eligible_categories") or [])
                     if c in valid_cats]
            if gcats and not gnames:
                g.update(eligible_type="categories",
                         eligible_categories=gcats)
            if g.get("discount_type") == "full":
                g["confirm_full_discount"] = True
            # Deterministic values win where present (exact dish names,
            # explicit numbers); Groq fills gaps.
            for k, v in g.items():
                merged.setdefault(k, v)
            if len(g) > 1:
                parser = "groq+rules"
        except Exception:
            parser = "rules (Groq unavailable)"
    if not merged.get("discount_type"):
        return None, parser
    # Preview parse: full discount still needs owner safety confirm at
    # publish; mark it so UI shows the confirm checkbox.
    needs_confirm = merged.get("discount_type") == "full"
    merged["_parsed"] = True
    rules = normalize_rules(merged, conn=conn)
    rules["parser"] = parser
    rules["needs_full_discount_confirm"] = needs_confirm
    rules["eligible_item_names"] = [
        m["name"] for m in items if m["id"] in rules["eligible_item_ids"]]
    return rules, parser


# ---------------------------------------------------------- dish highlight
def _highlight_dict(conn, row):
    item = conn.execute("SELECT * FROM menu_items WHERE id=?",
                        (row["menu_item_id"],)).fetchone()
    d = dict(row)
    if item:
        eff = effective_item(conn, dict(item))
        d["item"] = eff
        d["item_name"] = eff["name"]
    return d


def create_highlight(conn, menu_item_id, badge_text=None, priority=0,
                     starts_on=None, ends_on=None, source="manual",
                     created_by="owner"):
    ensure_coupon_schema(conn)
    item = conn.execute("SELECT * FROM menu_items WHERE id=?",
                        (menu_item_id,)).fetchone()
    if not item:
        raise CouponRuleError("Dish not found.")
    starts = starts_on or core.today().isoformat()
    ends = ends_on or starts
    if ends < starts:
        raise CouponRuleError("Highlight end date is before start date.")
    badge = re.sub(r"\s+", " ", str(badge_text or "Owner's pick")).strip()[:40]
    cur = conn.execute(
        """INSERT INTO dish_highlights(menu_item_id,badge_text,priority,
           starts_on,ends_on,status,source,created_by,created_at)
           VALUES(?,?,?,?,?,'active',?,?,?)""",
        (int(menu_item_id), badge or "Owner's pick", int(priority or 0),
         starts, ends, source, created_by, core._now()))
    conn.commit()
    row = conn.execute("SELECT * FROM dish_highlights WHERE id=?",
                       (cur.lastrowid,)).fetchone()
    return _highlight_dict(conn, row)


def active_highlight(conn, on=None):
    """One primary highlight: highest priority, then earliest start,
    then newest. Expired highlights simply stop showing (queue)."""
    ensure_coupon_schema(conn)
    on = (on or core.today()).isoformat() \
        if not isinstance(on, str) else on
    row = conn.execute(
        """SELECT * FROM dish_highlights WHERE status='active'
           AND starts_on<=? AND ends_on>=?
           ORDER BY priority DESC, starts_on ASC, id DESC LIMIT 1""",
        (on, on)).fetchone()
    return _highlight_dict(conn, row) if row else None


def list_highlights(conn):
    ensure_coupon_schema(conn)
    rows = conn.execute(
        "SELECT * FROM dish_highlights ORDER BY starts_on DESC, id DESC "
        "LIMIT 30").fetchall()
    today = core.today().isoformat()
    out = []
    for r in rows:
        d = _highlight_dict(conn, r)
        d["live"] = bool(r["status"] == "active"
                         and r["starts_on"] <= today <= r["ends_on"])
        out.append(d)
    return out


def turn_off_highlight(conn, highlight_id):
    ensure_coupon_schema(conn)
    cur = conn.execute(
        "UPDATE dish_highlights SET status='off' WHERE id=? AND status='active'",
        (highlight_id,))
    conn.commit()
    if cur.rowcount != 1:
        raise CouponRuleError("Highlight not found or already off.")
    return {"ok": True, "id": highlight_id, "status": "off"}


def parse_highlight_prompt(prompt, conn=None, items=None, settings=None):
    """'highlight Basque Cheesecake this weekend' -> preview dict."""
    items = items if items is not None else (
        menu_items(conn) if conn is not None else [])
    low = (prompt or "").lower()
    dishes = _find_dishes(low, items)
    if not dishes:
        raise CouponRuleError(
            "Name a dish to highlight, e.g. 'highlight Basque Cheesecake "
            "this weekend'.")
    import themes
    starts, ends = themes._parse_dates(prompt, None)
    badge = "Owner's pick"
    m = re.search(r"badge\s*[:\-]\s*([^.;\n]+)", prompt or "", re.I)
    if m:
        badge = m.group(1).strip()[:40]
    elif "weekend" in low:
        badge = "Weekend pick"
    elif "new" in low:
        badge = "New"
    return {"menu_item_id": dishes[0]["id"], "item_name": dishes[0]["name"],
            "badge_text": badge, "starts_on": starts.isoformat(),
            "ends_on": ends.isoformat(), "source": "prompt"}


# ------------------------------------------------------------- dish offers
def active_dish_offers(conn, on=None):
    ensure_coupon_schema(conn)
    on = (on or core.today()).isoformat() \
        if not isinstance(on, str) else on
    rows = conn.execute(
        """SELECT * FROM dish_offers WHERE status='active'
           AND starts_on<=? AND ends_on>=? ORDER BY id DESC""",
        (on, on)).fetchall()
    out = {}
    for r in rows:  # newest wins per dish
        out.setdefault(r["menu_item_id"], dict(r))
    return out


def sale_feed(conn, on=None):
    """Customer-facing sale surfacing feed: live dish offers (enriched
    with dish name/photo/prices) + live public coupons with eligible
    dish names resolved. One payload drives the homepage sale strip,
    hero pill, offers cards, menu/QR 'On offer today' rail and the
    checkout near-minimum hint, so an owner offer is impossible to
    miss without scrolling the menu. Empty lists = no strip rendered."""
    ensure_coupon_schema(conn)
    items = {m["id"]: m for m in menu_items(conn)}
    hl = active_highlight(conn, on)
    dish_offers = []
    for item_id, offer in active_dish_offers(conn, on).items():
        item = items.get(item_id)
        if not item or offer["offer_price_paise"] >= item["price_paise"]:
            continue
        save = item["price_paise"] - offer["offer_price_paise"]
        dish_offers.append({
            "kind": "dish_offer",
            "id": offer["id"],
            "menu_item_id": item_id,
            "name": item["name"],
            "category": item["category"],
            "img": item.get("img"),
            "price_paise": offer["offer_price_paise"],
            "original_price_paise": item["price_paise"],
            "save_paise": save,
            "save_percent": round(save * 100 / item["price_paise"]),
            "starts_on": offer["starts_on"],
            "ends_on": offer["ends_on"],
            "highlighted": bool(hl and hl["menu_item_id"] == item_id),
            "highlight_badge": hl["badge_text"]
            if hl and hl["menu_item_id"] == item_id else None,
        })
    dish_offers.sort(key=lambda d: (-d["save_percent"], d["name"]))
    coupons_out = []
    for o in core.list_public_offers(conn):
        d = dict(o)
        d["kind"] = "coupon"
        d["eligible_item_names"] = [
            items[i]["name"] for i in (d.get("eligible_item_ids") or [])
            if i in items]
        coupons_out.append(d)
    return {"dish_offers": dish_offers, "coupons": coupons_out,
            "has_sale": bool(dish_offers or coupons_out)}


def effective_item(conn, item, offers_map=None, highlight=False):
    """Menu item dict with dish-offer price + highlight badge applied.
    price_paise = what customer pays; original_price_paise = list price."""
    d = dict(item)
    d["original_price_paise"] = d["price_paise"]
    d["offer_price_paise"] = None
    offers_map = offers_map if offers_map is not None else \
        active_dish_offers(conn)
    offer = offers_map.get(d["id"])
    if offer and offer["offer_price_paise"] < d["price_paise"]:
        d["offer_price_paise"] = offer["offer_price_paise"]
        d["price_paise"] = offer["offer_price_paise"]
        d["dish_offer_ends_on"] = offer["ends_on"]
    # highlight=False = not supplied (do not fetch: active_highlight ->
    # _highlight_dict -> effective_item would recurse). Callers that want
    # the badge pass the active highlight explicitly.
    hl = highlight if highlight else None
    d["highlighted"] = bool(hl and hl["menu_item_id"] == d["id"])
    d["highlight_badge"] = hl["badge_text"] if d["highlighted"] else None
    return d


def create_dish_offer(conn, menu_item_id, offer_price_paise=None,
                      offer_price_rupees=None, starts_on=None, ends_on=None,
                      created_by="owner"):
    ensure_coupon_schema(conn)
    item = conn.execute("SELECT * FROM menu_items WHERE id=?",
                        (menu_item_id,)).fetchone()
    if not item:
        raise CouponRuleError("Dish not found.")
    price = offer_price_paise
    if price is None and offer_price_rupees is not None:
        price = round(float(offer_price_rupees) * 100)
    price = int(price or 0)
    if price <= 0 or price >= item["price_paise"]:
        raise CouponRuleError(
            f"Offer price must be below the list price "
            f"({rupees(item['price_paise'])}) and above ₹0.")
    starts = starts_on or core.today().isoformat()
    ends = ends_on or starts
    if ends < starts:
        raise CouponRuleError("Offer end date is before start date.")
    cur = conn.execute(
        """INSERT INTO dish_offers(menu_item_id,offer_price_paise,starts_on,
           ends_on,status,created_by,created_at)
           VALUES(?,?,?,?,'active',?,?)""",
        (int(menu_item_id), price, starts, ends, created_by, core._now()))
    conn.execute(
        """INSERT INTO dish_offer_audit(dish_offer_id,menu_item_id,action,
           old_price_paise,new_price_paise,staff_username,created_at)
           VALUES(?,?,'created',?,?,?,?)""",
        (cur.lastrowid, int(menu_item_id), item["price_paise"], price,
         created_by, core._now()))
    conn.commit()
    return {"id": cur.lastrowid, "menu_item_id": int(menu_item_id),
            "item_name": item["name"],
            "original_price_paise": item["price_paise"],
            "offer_price_paise": price, "starts_on": starts,
            "ends_on": ends, "status": "active"}


def turn_off_dish_offer(conn, offer_id, staff_username="owner"):
    ensure_coupon_schema(conn)
    row = conn.execute("SELECT * FROM dish_offers WHERE id=?",
                       (offer_id,)).fetchone()
    if not row or row["status"] != "active":
        raise CouponRuleError("Dish offer not found or already off.")
    conn.execute("UPDATE dish_offers SET status='off' WHERE id=?", (offer_id,))
    conn.execute(
        """INSERT INTO dish_offer_audit(dish_offer_id,menu_item_id,action,
           old_price_paise,new_price_paise,staff_username,created_at)
           VALUES(?,?,'turned_off',?,NULL,?,?)""",
        (offer_id, row["menu_item_id"], row["offer_price_paise"],
         staff_username, core._now()))
    conn.commit()
    return {"ok": True, "id": offer_id, "status": "off"}


def menu_manager(conn):
    ensure_coupon_schema(conn)
    items = menu_items(conn)
    offers_map = active_dish_offers(conn)
    hl = active_highlight(conn)
    enriched = [effective_item(conn, m, offers_map, hl) for m in items]
    for m in enriched:
        m["price_rupees"] = m["price_paise"] / 100
        m["original_price_rupees"] = m["original_price_paise"] / 100
    audit = [dict(r) for r in conn.execute(
        "SELECT * FROM dish_offer_audit ORDER BY id DESC LIMIT 20").fetchall()]
    return {
        "items": enriched,
        "categories": sorted({m["category"] for m in items}),
        "highlight": hl,
        "highlights": list_highlights(conn),
        "dish_offers": [dict(r) for r in conn.execute(
            "SELECT * FROM dish_offers ORDER BY id DESC LIMIT 30").fetchall()],
        "dish_offer_audit": audit,
        "offers": list_offers_admin(conn),
        "owner_audit": list_audit(conn, 30),
    }


# ------------------------------------------------- owner delete / pause liberty
def audit(conn, entity_type, entity_id, entity_label, action,
          staff_username="owner", staff_role="owner", detail=""):
    ensure_coupon_schema(conn)
    cur = conn.execute(
        """INSERT INTO owner_audit(entity_type,entity_id,entity_label,
           action,staff_username,staff_role,detail,created_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (entity_type, entity_id, str(entity_label or "")[:200], action,
         staff_username, staff_role, str(detail or "")[:500], core._now()))
    return cur.lastrowid


def list_audit(conn, limit=50):
    ensure_coupon_schema(conn)
    return [dict(r) for r in conn.execute(
        "SELECT * FROM owner_audit ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 200)),)).fetchall()]


def _offer_row(conn, offer_id):
    ensure_coupon_schema(conn)
    row = conn.execute("SELECT * FROM offers WHERE id=?",
                       (offer_id,)).fetchone()
    if not row:
        raise CouponRuleError("Coupon not found.")
    return row


def delete_coupon(conn, offer_id, staff_username="owner",
                  staff_role="owner"):
    """Soft-delete: status='deleted'. Past orders/redemptions/audit stay;
    checkout rejects it immediately (offer_status != live)."""
    row = _offer_row(conn, offer_id)
    if row["status"] == "deleted":
        raise CouponRuleError("Coupon already deleted.")
    conn.execute("UPDATE offers SET status='deleted' WHERE id=?", (offer_id,))
    audit_id = audit(conn, "coupon", offer_id, row["coupon_code"],
                     "deleted", staff_username, staff_role,
                     f"was {row['status']}; {row['title']}")
    conn.commit()
    return {"ok": True, "id": offer_id, "coupon_code": row["coupon_code"],
            "status": "deleted", "audit_id": audit_id,
            "message": f"Coupon {row['coupon_code']} deleted — it no "
                       "longer works at checkout. Past orders and "
                       "redemptions are kept."}


def pause_coupon(conn, offer_id, staff_username="owner", staff_role="owner"):
    row = _offer_row(conn, offer_id)
    if row["status"] == "deleted":
        raise CouponRuleError("Deleted coupon cannot be paused.")
    if row["status"] == "paused":
        raise CouponRuleError("Coupon already paused.")
    conn.execute("UPDATE offers SET status='paused' WHERE id=?", (offer_id,))
    audit_id = audit(conn, "coupon", offer_id, row["coupon_code"],
                     "paused", staff_username, staff_role)
    conn.commit()
    return {"ok": True, "id": offer_id, "coupon_code": row["coupon_code"],
            "status": "paused", "audit_id": audit_id}


def resume_coupon(conn, offer_id, staff_username="owner", staff_role="owner"):
    row = _offer_row(conn, offer_id)
    if row["status"] == "deleted":
        raise CouponRuleError("Deleted coupon cannot be resumed. "
                              "Create a new coupon instead.")
    if row["status"] == "published":
        raise CouponRuleError("Coupon already live.")
    conn.execute("UPDATE offers SET status='published' WHERE id=?",
                 (offer_id,))
    audit_id = audit(conn, "coupon", offer_id, row["coupon_code"],
                     "resumed", staff_username, staff_role)
    conn.commit()
    return {"ok": True, "id": offer_id, "coupon_code": row["coupon_code"],
            "status": "published", "audit_id": audit_id}


def edit_coupon(conn, offer_id, data, staff_username="owner",
                staff_role="owner"):
    """Edit rules/title/dates/limits. Code itself is immutable (printed
    codes/history); delete + recreate to change a code."""
    row = _offer_row(conn, offer_id)
    if row["status"] == "deleted":
        raise CouponRuleError("Deleted coupon cannot be edited.")
    current = rules_from_offer(row)
    merged = {**current, **(data.get("coupon_rules") or data.get("rules")
                            or data)}
    rules = normalize_rules(merged, conn=conn)
    starts = data.get("starts_on") or row["starts_on"]
    ends = data.get("ends_on") or row["ends_on"]
    if ends < starts:
        raise CouponRuleError("End date is before start date.")
    title = (data.get("title") or "").strip() or row["title"]
    update_offer_rules(
        conn, offer_id, title, rules, starts, ends,
        data.get("per_customer_limit", row["per_customer_limit"]),
        data.get("total_redemption_limit",
                 row["total_redemption_limit"]
                 if "total_redemption_limit" in row.keys() else None),
        banner_prompt=row["banner_prompt"])
    # update_offer_rules sets published; preserve paused state.
    if row["status"] == "paused":
        conn.execute("UPDATE offers SET status='paused' WHERE id=?",
                     (offer_id,))
    audit_id = audit(conn, "coupon", offer_id, row["coupon_code"],
                     "edited", staff_username, staff_role, rules["terms"])
    conn.commit()
    return {"ok": True, "id": offer_id, "coupon_code": row["coupon_code"],
            "status": row["status"], "title": title,
            "starts_on": starts, "ends_on": ends, "audit_id": audit_id,
            **rules}
