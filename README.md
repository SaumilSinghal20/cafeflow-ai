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

## Run it (free, offline, zero dependencies)

Requires only Python 3.10+ (standard library). No pip installs, no API keys.

```bash
cd ~/workspace/cafeflow-ai
python3 seed.py --force     # seed 10,000 synthetic customers (deterministic)
python3 app.py --port 8000  # http://127.0.0.1:8000
```

Owner demo login: **owner / cafeflow-demo** (local demo only; override with
`CAFEFLOW_OWNER_USER` / `CAFEFLOW_OWNER_PASSWORD` env vars).

Run tests:

```bash
python3 -m unittest discover -s tests -v   # 22 tests
```

## Stack (chosen for reliability + zero cost)

| Layer | Choice | Why |
|---|---|---|
| Backend | Python stdlib `http.server` | Runs anywhere, no dependencies, no paid hosting needed for demo |
| Database | SQLite (`sqlite3` stdlib) | Real SQL, indexes, transactions; trivially migrates to Postgres |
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
static/ (index.html, styles.css, app.js)  --fetch JSON-->  app.py (HTTP layer)
                                                              |
                                                           core.py (business logic,
                                                           prompt parser, coupon rules)
                                                              |
                                                        SQLite (data/cafeflow.db)
seed.py -- deterministic synthetic data (random seed 42) --> SQLite
tests/test_cafeflow.py -- 22 unit tests over core logic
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
- Single demo owner login, in-memory sessions; not production auth.
- No POS/billing integration, payments, or multi-cafe tenancy yet.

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
> 22 automated tests cover reservation conflicts, coupon rules, redemption
> eligibility, segmentation and prompt queries.

Do **not** claim: a real cafe client, real customers, live WhatsApp campaigns,
revenue, or ad results — none of that has happened yet.
