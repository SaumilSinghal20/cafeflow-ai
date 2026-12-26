"""Dead-Hours Filler v1 (Phase B4, USP).

Learns occupancy by weekday/hour from reservations + QR orders, finds the
quiet slots, and proposes a targeted offer to past customers who consented
to marketing. Owner approves with their OWN coupon code (owner-only rule);
approval creates the offer + campaign + mock WhatsApp log via messaging.py.
Segment is consent-only and excludes prank-flagged customers.
"""
from collections import defaultdict
from datetime import date, timedelta

import core
import coupons
import messaging

CAPACITY_COVERS = core.SLOT_CAPACITY_COVERS  # 40 guests per slot
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
            "Saturday", "Sunday"]


class DeadHoursError(ValueError):
    pass


def occupancy_grid(conn):
    """Average covers per weekday/hour. Reservations contribute party_size;
    QR orders contribute ~2 covers each (table order proxy). Averages are
    per distinct date observed for that weekday, so seeded history and
    live data blend sensibly."""
    covers = defaultdict(int)
    dates_seen = defaultdict(set)
    for r in conn.execute(
            """SELECT date, time, party_size FROM reservations
               WHERE status IN ('confirmed','hold')"""):
        try:
            d = date.fromisoformat(r["date"])
            hour = int(str(r["time"])[:2])
        except (TypeError, ValueError):
            continue
        covers[(d.weekday(), hour)] += r["party_size"] or 0
        dates_seen[d.weekday()].add(r["date"])
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name='orders'").fetchone():
        for r in conn.execute(
                """SELECT placed_at FROM orders WHERE status != 'cancelled'"""):
            try:
                d = date.fromisoformat(str(r["placed_at"])[:10])
                hour = int(str(r["placed_at"])[11:13])
            except (TypeError, ValueError):
                continue
            covers[(d.weekday(), hour)] += 2
            dates_seen[d.weekday()].add(d.isoformat())
    grid = []
    for weekday in range(7):
        n_dates = max(1, len(dates_seen.get(weekday, ())))
        for hour in range(10, 23):
            avg = covers.get((weekday, hour), 0) / n_dates
            grid.append({
                "weekday": weekday, "weekday_name": WEEKDAYS[weekday],
                "hour": hour, "time": f"{hour:02d}:00",
                "avg_covers": round(avg, 1),
                "occupancy_pct": round(100 * avg / CAPACITY_COVERS),
                "sample_dates": len(dates_seen.get(weekday, ())),
            })
    return grid


def quiet_slots(conn, limit=5, max_occupancy_pct=45):
    """Quietest weekday slots with enough history to trust."""
    grid = [g for g in occupancy_grid(conn)
            if g["sample_dates"] >= 2 and g["occupancy_pct"] <= max_occupancy_pct]
    grid.sort(key=lambda g: (g["occupancy_pct"], g["weekday"], g["hour"]))
    return grid[:limit]


def segment_customers(conn, limit=500):
    """Past customers who consented to marketing. Consent-only, always."""
    rows = conn.execute(
        """SELECT id, name, phone, last_visit, visit_count
           FROM customers
           WHERE consent_marketing = 1 AND visit_count > 0
             AND prank_flag = 0
           ORDER BY last_visit DESC LIMIT ?""", (int(limit),)).fetchall()
    total = conn.execute(
        """SELECT COUNT(*) n FROM customers
           WHERE consent_marketing = 1 AND visit_count > 0 AND prank_flag = 0"""
    ).fetchone()["n"]
    return {"total": total, "customers": [dict(r) for r in rows]}


def proposal(conn):
    slots = quiet_slots(conn)
    seg = segment_customers(conn, limit=1)
    # Prefer weekday afternoons (classic dead hours) for the headline
    # suggestion; full quiet list still shows every slot.
    best = next((g for g in slots
                 if g["weekday"] < 5 and 14 <= g["hour"] <= 18),
                slots[0] if slots else None)
    suggestion = None
    if best:
        # Study-slot angle for weekday afternoons, date angle for evenings.
        if best["hour"] < 17:
            angle, category = "Student study-slot", "all coffees"
        else:
            angle, category = "Quiet-evening date table", "desserts"
        suggestion = {
            "angle": angle, "category": category, "discount_percent": 20,
            "weekday_name": best["weekday_name"], "time": best["time"],
            "occupancy_pct": best["occupancy_pct"],
            "pitch": (f"{best['weekday_name']} {best['time']} runs at "
                      f"~{best['occupancy_pct']}% full. A {angle.lower()} "
                      f"offer to {seg['total']} past customers who opted in "
                      "could fill those tables."),
        }
    return {
        "quiet_slots": slots,
        "segment_size": seg["total"],
        "segment_note": "Past customers with marketing consent only; "
                        "prank-flagged excluded.",
        "suggestion": suggestion,
        "needs_coupon_code": True,
        "note": "Approve with your own coupon code — the system never "
                "invents one. Messages are mock-logged in demo.",
    }


def approve(conn, coupon_code, discount_percent=20, category="all coffees",
            valid_days=7, max_recipients=500, messaging_settings=None,
            weekday_name=None, time_label=None, rules_override=None):
    """Owner approval: create offer + campaign to consent segment."""
    code = core._require_owner_coupon(coupon_code)  # owner-only rule
    if conn.execute("SELECT 1 FROM offers WHERE coupon_code = ?",
                    (code,)).fetchone():
        raise DeadHoursError(f"Coupon code {code} already exists. Choose another.")
    coupons.ensure_coupon_schema(conn)
    if rules_override:
        rules = coupons.normalize_rules(
            {"discount_percent": int(discount_percent), **rules_override},
            conn=conn)
    else:
        discount = int(discount_percent)
        if not 1 <= discount <= 90:
            raise DeadHoursError("Discount must be between 1 and 90%.")
        rules = coupons.normalize_rules(
            {"discount_type": "percent", "discount_percent": discount},
            conn=conn)
        if category and category != "everything":
            rules["legacy_category"] = category.lower()
            rules["terms"] = f"{discount}% off {category}"
    discount = rules["discount_percent"]
    seg = segment_customers(conn, limit=max_recipients)
    starts = core.today()
    ends = starts + timedelta(days=int(valid_days) - 1)
    slot_label = " ".join(x for x in [weekday_name, time_label] if x) or "quiet hours"
    offer_id = coupons.insert_offer(
        conn, f"Dead-hours {slot_label}: {rules['terms']}", code, rules,
        "inactive", starts.isoformat(), ends.isoformat(), 1,
        category=rules.get("legacy_category"))
    cur = conn.execute(
        """INSERT INTO campaigns (name, offer_id, inactive_days, recipient_count, created_at)
           VALUES (?, ?, 0, ?, ?)""",
        (f"Dead-Hours Filler ({slot_label})", offer_id,
         len(seg["customers"]), core._now()))
    campaign_id = cur.lastrowid
    for c in seg["customers"]:
        conn.execute(
            "INSERT OR IGNORE INTO campaign_recipients (campaign_id, customer_id) "
            "VALUES (?, ?)", (campaign_id, c["id"]))
        messaging.send_message(
            conn, c["phone"],
            f"Hi {c['name'].split()[0]}, {slot_label} is our quiet time at "
            f"Brew & Bean — use code {code}: {rules['terms']}, valid till "
            f"{ends.isoformat()}. Reply STOP to opt out.",
            customer_id=c["id"], campaign_id=campaign_id,
            settings=messaging_settings, kind="offer",
            offer_params=[c['name'].split()[0], str(discount), code,
                          ends.isoformat()])
    conn.commit()
    return {
        "campaign_id": campaign_id, "offer_id": offer_id, "coupon_code": code,
        "segment_total": seg["total"],
        "recipients_messaged_mock": len(seg["customers"]),
        "starts_on": starts.isoformat(), "ends_on": ends.isoformat(),
        "slot": slot_label, "terms": rules["terms"],
    }
