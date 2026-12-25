# CafeFlow AI — Cafe Website + Automation Platform (Demo)

A full-stack demo of a cafe automation system: public website with table
reservations and feedback, an owner dashboard with a natural-language prompt
box, inactive-customer win-back campaigns, and an AI-style offer-banner
generator where **the owner creates the coupon code** (the system never
invents one).

> **Honest status:** This is a personal project / demo for a fictional cafe
> ("Brew & Bean", Agra). All 10,000 customers are **synthetic seeded data**.
> WhatsApp sending is **mocked** (log rows only). There is no real client,
> no real customers, no revenue, and no live messaging yet.

## Run it (Flask backend, Phase B1/B2/B3)

Live demo: https://cafeflow-ai.onrender.com (Render free tier; cold start
~50s after idle, synthetic DB reseeds on restart).

```bash
cd ~/workspace/cafeflow-ai
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py --force   # seed 10,000 synthetic customers (deterministic)
.venv/bin/python app.py --port 8000 # http://127.0.0.1:8000
# production: gunicorn app:app --bind 0.0.0.0:$PORT
```

Backend architecture, DB-layer decision, API map, anti-prank reservation
defence and roadmap: see `FLASK_BACKEND.md`.

Owner demo login: **owner / cafeflow-demo** (local demo only; override with
`CAFEFLOW_OWNER_USER` / `CAFEFLOW_OWNER_PASSWORD` env vars).

Run tests:

```bash
.venv/bin/python -m unittest discover -s tests -v   # 60 tests
```

## Stack (chosen for reliability + zero cost)

| Layer | Choice | Why |
|---|---|---|
| Backend | Flask 3.1 + gunicorn (app factory, blueprints) | Routing/sessions/test client without framework weight; service layer (`core.py`, `orders.py`) framework-free |
| Database | SQLite (raw `sqlite3`, WAL) | Real SQL, indexes, transactions; ORM deferred deliberately — see FLASK_BACKEND.md |
| Frontend | Vanilla HTML/CSS/JS + Canvas | No build step; banner PNGs rendered client-side with exact text overlay |
| "AI" parsing | Local rule-based intent/offer parser | Free and offline; designed to swap in an LLM API later behind the same interface |

## Features

**Public website**
- Hero with live offer, menu, offers grid (auto-expired offers disappear)
- Table reservation with per-slot capacity (40 covers / 12 tables),
  double-booking prevention with a clear "slot full" rejection, confirmation code
- Feedback form feeding the owner dashboard
- Coupon redemption with expiry, per-customer limit and private-offer eligibility checks
- FAQ chat widget (rule-based answers: menu, timings, location, reservations,
  offers; human-handoff message)

**QR ordering + kitchen + counter (built, B2 APIs + B3 pages)**
- `/order` — table QR entry (`?table=W2&token=...`; labelled demo table
  picker when no QR), name+phone session with welcome-back/usual-item,
  menu with photos, cart + kitchen notes, owner-coupon field, GST bill,
  pay online (mock, labelled) or pay at counter, live status polling with
  waiting-time range, add-more-items, silent service buttons
  (water/waiter/clean/bill)
- `/kitchen` — KDS board (owner login in demo): big table numbers, oldest
  first, age timers with delay highlight, payment badges, beep on new
  order (mutable), Accept/Preparing/Ready/Served/Cancel, service strip
- `/counter` — cash-pending orders, mark cash received, today's cash
  total, print-friendly receipt
- Owner dashboard: today's orders panel, printable table QR sheet
  (vendored MIT QR library, no CDN), suspicious-reservations panel
- 12 floor-plan tables with secret QR tokens, table sessions, customer
  recognition by phone (Mehmaan Memory seed: returning flag, usual item)
- Order placement: server-computed totals in paise, GST, owner-coupon
  validation, idempotency keys, mock online payment (auto-accept) vs
  cash-at-counter (staff accept), waiting-time estimate range
- Kitchen queue + state machine (placed→accepted→preparing→ready→served→
  closed, invalid transitions rejected), counter cash marking, owner
  orders summary. Real Razorpay, staff roles and WhatsApp not built yet;
  online payment is a labelled mock.

**Customer auth (phone code sign-in)**
- Sign in with phone + 6-digit code (mock WhatsApp log in demo; code shown
  labelled demo-only, never returned when `CAFEFLOW_DEMO_MODE=0`). Codes
  hashed at rest, 5-min expiry, 5 attempts max, rate-limited, signed
  HttpOnly session separate from owner login
- Booking a table requires verified phone — the sign-in code replaces the
  old hold-confirm step; account drawer shows my reservations (cancel own
  only), my table orders, usual item, visits, offers-consent toggle
- Guest QR ordering at the table stays frictionless; signed-in customers
  get name/phone prefilled and order history linked by phone
- All cafe dates/times are Asia/Kolkata regardless of server timezone
  (past-date bookings rejected server-side)

**Anti-prank reservations**
- One active reservation per phone per day; free tier up to 6 guests
  (larger/flagged/peak = refundable token deposit, HTTP 402)
- 10-minute hold-and-confirm with phone code (demo: mock WhatsApp log),
  expired holds release capacity; free bookings capped at 80% of a slot
  (walk-in buffer); rate limits, honeypot, no-show reputation flag,
  owner suspicious-source view + one-tap cancel-all

**Owner dashboard**
- Metrics: reservations today/upcoming, average rating, repeat vs new,
  inactive (45+ days) count, live offers, redemptions
- **AI prompt box** — natural-language, read-only queries over live data, and it
  shows which query it ran:
  - "recent 5 reservations" (any N)
  - "who has not visited in 45 days" (any X)
  - "today's feedback" / "average rating"
  - "repeat vs new customers this month"
  - "top offer redemptions"
- **Offer-banner generator** — owner types a prompt
  ("20% off on all coffees this weekend, cozy vibe"), the parser extracts
  discount/category/duration, the banner is rendered in 16:9 and square sizes
  with exact text + coupon overlay, downloadable as PNG, and publishing puts it
  live on the public site with auto-expiry.
  **Publishing without an owner-entered coupon code is blocked.**
- **Inactive-customer automation** — segment by inactivity threshold, owner
  sets the coupon code, campaign writes a clearly-labelled mock WhatsApp log,
  eligibility list is enforced at redemption.

## Architecture

```
static/ (index.html, styles.css, app.js)  --fetch JSON-->  cafeflow/ (Flask factory
                                                              + blueprints)
                                                              |
                                              core.py + orders.py (service layer,
                                              coupon rules, order engine)
                                                              |
                                                        SQLite (data/cafeflow.db)
seed.py -- deterministic synthetic data (random seed 42) --> SQLite
tests/ -- 42 tests (22 core unit + 20 Flask API/order/anti-prank)
```

Key design decisions:
- **Owner-only coupons:** `publish_banner_offer` and `create_inactive_campaign`
  both call `_require_owner_coupon()`; there is no code path that generates a
  coupon code. Duplicate codes are rejected.
- **Safe prompt box:** intents map to fixed, parameterised read-only queries —
  no arbitrary SQL or code execution from user text.
- **Exact banner text:** the photo is a background asset; discount text, dates
  and the coupon code are drawn by Canvas code, so they can never be
  misspelled or altered by an image model.
- **Capacity as data:** slot limits are constants in `core.py`, checked inside
  the reservation transaction path.

## Honest limitations (demo)

- Synthetic data only; visit history is simulated, not from a real POS.
- WhatsApp/email sending is mocked — no messages leave the machine.
- The "AI" is a local rule-based parser, not an LLM; it handles the documented
  intents, not arbitrary questions.
- Banner background is a single demo asset, not per-prompt image generation.
- Single demo owner login (signed-cookie session); staff roles not built yet.
- No POS/billing integration or multi-cafe tenancy yet; payments are mock
  (online_mock/cash), QR ordering + kitchen frontend pages not built yet.

## Production roadmap

1. Postgres (schema is already relational) + proper auth, backups, monitoring.
2. WhatsApp Business Platform API with approved templates, consent + opt-out,
   frequency caps (marketing ~₹1.02/msg, utility ~₹0.14/msg in India + GST).
3. POS integration: API/webhook if available, else daily CSV import of
   phone/date/amount so "inactive" reflects real visits.
4. LLM API behind the existing parser interface (owner queries + offer parsing),
   image-generation API for banner backgrounds — keys server-side only.
5. Multi-tenant cafes, Razorpay deposits for no-show protection, Google review flow.

## Resume bullets (honest, usable after this build)

> **CafeFlow AI** — Full-stack cafe automation platform (Python, SQLite,
> vanilla JS/Canvas) with table reservations and double-booking prevention,
> feedback collection, and an owner dashboard that answers natural-language
> queries ("recent 5 reservations", "customers inactive 45+ days") over live
> data via a safe read-only intent parser.
>
> Built inactive-customer segmentation and win-back campaigns over a seeded
> 10,000-customer synthetic dataset, with owner-created coupon codes enforced
> in code (publishing without an owner code is blocked), eligibility and
> per-customer redemption limits, and a mock WhatsApp send log.
>
> Implemented a prompt-to-banner offer generator: parses discount/category/
> duration from an owner prompt and renders downloadable 16:9 and square
> banners with exact text/coupon overlay; published offers auto-expire.
> 42 automated tests cover reservation conflicts, coupon rules, redemption
> eligibility, segmentation, prompt queries, order totals/GST, idempotency,
> kitchen state machine and anti-prank reservation limits.

Do **not** claim: a real cafe client, real customers, live WhatsApp campaigns,
revenue, or ad results — none of that has happened yet.
