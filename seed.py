"""Deterministic synthetic seed for CafeFlow AI.

Generates clearly-synthetic demo data (example.com emails, 90000xxxxx phones).
No real customers. Usage:
    python3 seed.py                 # 10,000 customers into data/cafeflow.db
    python3 seed.py --customers 500 --db /tmp/test.db --force
"""
import argparse
import os
import random
from datetime import date, timedelta

import core

FIRST = ["Aarav", "Ananya", "Arjun", "Diya", "Kabir", "Meera", "Rohan", "Sanya",
         "Vikram", "Priya", "Aditya", "Ishita", "Karan", "Neha", "Rahul", "Pooja",
         "Manish", "Kavita", "Sahil", "Ritika", "Nikhil", "Shruti", "Varun", "Anjali",
         "Deepak", "Simran", "Aman", "Tanvi", "Rajat", "Divya"]
LAST = ["Sharma", "Verma", "Gupta", "Singh", "Agarwal", "Mishra", "Yadav", "Chauhan",
        "Saxena", "Tiwari", "Pandey", "Chaturvedi", "Bansal", "Maheshwari", "Srivastava"]
COMMENTS = ["Great coffee, cozy place.", "Loved the croissant.", "Service was a bit slow.",
            "Perfect for working with laptop.", "Best cold brew in the area.",
            "Ambience is beautiful.", "Pasta was okay, coffee excellent.",
            "Staff is polite and quick.", "Will come again with family.",
            "Nice place near the Taj side."]


def seed(db_path, customers=10000, force=False):
    if force and os.path.exists(db_path):
        os.remove(db_path)
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = core.connect(db_path)
    core.init_db(conn)
    existing = conn.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
    if existing and not force:
        print(f"DB already has {existing} customers; use --force to reseed.")
        return conn

    rng = random.Random(42)  # deterministic
    today = core.today()

    rows = []
    for i in range(customers):
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        phone = f"90000{i:05d}"                      # synthetic range
        email = f"customer{i}@example.com"           # synthetic
        created_days_ago = rng.randint(0, 720)
        created = today - timedelta(days=created_days_ago)
        bucket = rng.random()
        if bucket < 0.40:
            last_days = rng.randint(0, 30)
        elif bucket < 0.65:
            last_days = rng.randint(31, 60)
        elif bucket < 0.85:
            last_days = rng.randint(61, 120)
        else:
            last_days = rng.randint(121, 365)
        last_days = min(last_days, created_days_ago)
        last_visit = today - timedelta(days=last_days)
        visit_count = max(1, int(rng.expovariate(1 / 6)) + (3 if last_days <= 30 else 0))
        spend = visit_count * rng.randint(180, 650)
        consent = 0 if rng.random() < 0.05 else 1
        rows.append((name, phone, email, created.isoformat(), last_visit.isoformat(),
                     visit_count, spend, consent))
    conn.executemany(
        """INSERT INTO customers
           (name, phone, email, created_at, last_visit, visit_count, total_spend, consent_marketing)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", rows)

    cust = conn.execute("SELECT id, name, phone FROM customers").fetchall()

    # Reservations: past 60 days + next 14 days, plus a few today.
    res_rows = []
    for j in range(700):
        c = cust[rng.randrange(len(cust))]
        offset = rng.randint(-60, 14)
        d = today + timedelta(days=offset)
        t = rng.choice(core.TIME_SLOTS)
        party = rng.randint(1, 8)
        code = f"BB-SEED{j:04d}"
        created = min(d - timedelta(days=rng.randint(0, 5)), today).isoformat() + "T10:00:00"
        res_rows.append((c["id"], c["name"], c["phone"], d.isoformat(), t, party, code, created, None))
    today_tables = ["W2", "C2", "G1", "W1", "B1", "C1"]
    for j in range(6):  # today's reservations so the dashboard is alive
        c = cust[rng.randrange(len(cust))]
        res_rows.append((c["id"], c["name"], c["phone"], today.isoformat(),
                         core.TIME_SLOTS[2 + j], rng.randint(2, 6),
                         f"BB-TODAY{j}", today.isoformat() + "T09:00:00",
                         today_tables[j]))
    conn.executemany(
        """INSERT OR IGNORE INTO reservations
           (customer_id, name, phone, date, time, party_size, confirmation_code, created_at, table_code)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", res_rows)

    fb_rows = []
    for j in range(900):
        c = cust[rng.randrange(len(cust))]
        days_ago = rng.randint(0, 90)
        created = (today - timedelta(days=days_ago)).isoformat() + f"T{rng.randint(10,21):02d}:15:00"
        rating = rng.choices([1, 2, 3, 4, 5], weights=[2, 4, 12, 34, 48])[0]
        fb_rows.append((c["id"], c["name"], c["phone"], rating, rng.choice(COMMENTS), created))
    for j in range(5):  # today's feedback
        c = cust[rng.randrange(len(cust))]
        fb_rows.append((c["id"], c["name"], c["phone"], rng.choice([4, 5, 5]),
                        rng.choice(COMMENTS), today.isoformat() + "T12:30:00"))
    conn.executemany(
        "INSERT INTO feedback (customer_id, name, phone, rating, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)", fb_rows)

    # Owner-created demo offers (codes set by the fictional owner in this seed).
    conn.executemany(
        """INSERT OR IGNORE INTO offers
           (title, discount_percent, category, coupon_code, audience, status,
            starts_on, ends_on, per_customer_limit, banner_prompt, created_at)
           VALUES (?, ?, ?, ?, 'public', 'published', ?, ?, 1, ?, ?)""",
        [
            ("20% OFF — All Coffees", 20, "all coffees", "WEEKEND20",
             (today - timedelta(days=1)).isoformat(), (today + timedelta(days=6)).isoformat(),
             "20% off on all coffees this weekend, cozy vibe", today.isoformat()),
            ("15% OFF — Breakfast", 15, "breakfast", "MORNING15",
             (today - timedelta(days=10)).isoformat(), (today - timedelta(days=1)).isoformat(),
             "15% off breakfast, morning vibe", today.isoformat()),
        ])

    # Some redemptions for WEEKEND20 so 'top offers' has data.
    offer_id = conn.execute(
        "SELECT id FROM offers WHERE coupon_code='WEEKEND20'").fetchone()["id"]
    red = [(offer_id, cust[rng.randrange(len(cust))]["id"],
            cust[rng.randrange(len(cust))]["phone"], today.isoformat() + "T13:00:00")
           for _ in range(37)]
    conn.executemany(
        "INSERT INTO redemptions (offer_id, customer_id, phone, redeemed_at) VALUES (?, ?, ?, ?)",
        red)

    conn.commit()
    counts = {t: conn.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
              for t in ["customers", "reservations", "feedback", "offers", "redemptions"]}
    print(f"Seeded synthetic demo data into {db_path}: {counts}")
    return conn


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=10000)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(__file__), "data", "cafeflow.db"))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    seed(args.db, customers=args.customers, force=args.force)
