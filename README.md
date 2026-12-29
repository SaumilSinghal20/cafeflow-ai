# CafeFlow AI — Cafe Website + Repeat-Revenue Automation (Demo)

One system for a cafe: ambience-first website, table reservations, QR
ordering, kitchen display, counter, and an owner dashboard that remembers
regulars, wins back inactive customers, and fills dead hours. Ordering is
how customer data enters; repeat revenue is the product.

**Live demo:** https://cafeflow-ai.onrender.com
(Render free tier — first load after idle can take ~50s; synthetic data
reseeds on restart.)

> **Honest status:** personal project for a fictional cafe ("Brew & Bean",
> Agra). No real client, no real customers, no revenue yet.

## Screenshots

Screenshot files are kept locally (binary files don't go through the
repo's snapshot push, so they aren't tracked on GitHub — see the live
demo instead):

- `screenshots/final-home-desktop.png` — homepage hero
- `screenshots/fix6-held-360.png` — mobile table-held card + token step
- `screenshots/fix6-expired-360.png` — hold expired, table released
- `screenshots/final-admin-desktop.png` — owner dashboard

## Features

- **Website** — photographic hero, interactive floor plan (pick your exact
  table), signature drink, menu, gallery, offers, feedback, dark mode,
  mobile-first (360px, keyboard-accessible tables, WCAG AA contrast)
- **Reservations + payments** — verified-phone booking, per-table
  Free/Taken slots, past slots disabled (IST), 10-minute seat-hold
  checkout session (seat locked while you pay; expiry releases it).
  Rule table: same-day table-only = free; future table-only (≤7 days) =
  ₹300/₹500 token, adjusted in the bill, refunded on cancel ≥2h before;
  table + pre-ordered food = NO table charge, food payment itself
  confirms the seat; QR food-only = food payment only. **Food payment is
  non-refundable** (pre-order and QR). Exactly one coupon per bill;
  first verified registration gets a one-time welcome coupon
  (default 15% up to ₹150, owner-configurable). Pre-orders appear in
  the kitchen as upcoming and fire at the slot.
- **QR ordering** (`/order`) — stable table QR token (deterministic
  HMAC, survives demo DB reseeds/deploys), welcome-back/usual-item
  recognition by phone, cart + notes, owner coupon, GST bill, pay online
  or at counter, live status + waiting-time range, silent service buttons
- **Kitchen** (`/kitchen`) — KDS board, age timers, payment badges,
  Accept → Preparing → Ready → Served
- **Counter** (`/counter`) — cash-pending orders, mark received, receipt,
  verified guest check-in (booking reference/phone + one-time PIN),
  late-guest reallocation (missed slot + PIN/QR → staff allot same/another
  free table, token credit carries; unpaid guests seated with no credit;
  no table free → waitlist with credit preserved)
- **Owner admin** (`/admin`) — metrics, **AI Data Assistant** (ask in
  English/Hinglish: sales, transactions, token payments, refunds/credits,
  bookings, no-shows/late guests, top items, repeat customers, coupon
  redemptions, kitchen orders, staff actions — allowlisted intents mapped
  to fixed read-only queries, phones masked, manager read-only),
  **AI Banner Designer** (prompt describes design + offer + dates, instant
  preview, owner coupon, publish pushes live to homepage + QR ordering,
  auto-expire, version history/unpublish/rollback), inactive-customer
  win-back, Dead-Hours Filler, festival theme packs by prompt, staff
  roles, printable table QRs
- **Owner-only coupons + Coupon Builder v2** — the system never invents
  a coupon code; publishing without an owner-entered code is blocked in
  code. Every coupon (manual/banner/theme/Dead-Hours/campaign) configures
  valid-on (all items / categories / specific dishes), percent / flat ₹ /
  full discount (safety confirm), minimum order, maximum discount cap,
  dates and limits; server applies it to the eligible subtotal only with
  per-item bill allocation. AI prompts parse rules for owner edit.
  Festival greeting carries a spotlight dish card; owner can highlight a
  dish (homepage signature + menu/QR top) or set a direct dish-offer
  price (strike-through, coupon applies after). Owner liberty: delete /
  pause / resume / edit coupons, banners and themes (soft-delete, audit
  log, history preserved, manager view-only)

## Tech stack

Flask 3.1 + gunicorn (app factory, blueprints), raw `sqlite3` (WAL,
real SQL/transactions; ORM deliberately deferred), vanilla HTML/CSS/JS +
Canvas, no build step. Modular monolith — see `FLASK_BACKEND.md` for the
architecture and `FLOW_DIAGRAMS.md` for product flows.

## What's mocked

- **Payments** — Razorpay integration is code-complete but env-gated;
  without test keys in env, checkout/token payment is a labelled mock.
  No keys in the repo.
- **WhatsApp / OTP** — sends are mock log rows unless WhatsApp Cloud env (free Meta test-number demo: see `WHATSAPP_DEMO.md`)
  vars are set; sign-in codes are shown labelled demo-only and never
  returned when `CAFEFLOW_DEMO_MODE=0`.
- **Data** — 10,000 synthetic seeded customers; the cafe, menu, contact
  details and visit history are fictional.
- **AI providers (env-gated)** — `GROQ_API_KEY` (fast
  `llama-3.1-8b-instant`, 4s timeout) may classify data questions into the
  same allowlisted intents and draft banner copy; it never writes SQL and
  never invents coupons/discounts. `GEMINI_API_KEY`
  (`gemini-2.5-flash-image`) may generate the banner background image
  (compressed to WebP/JPEG ≤1200px). Keys are server-side only, never
  sent to the browser or logged. Without keys — or on free-tier quota/
  provider failure — everything falls back instantly to the rule parser +
  pre-designed theme-pack photo, clearly labelled in admin.
- **Performance** — banner preview is instant (rule template first, AI
  enrichment in background with status polling, identical prompts cached),
  live banner SVG served cached-static (ETag/5-min), data-assistant
  queries indexed with a 20s result cache for aggregates, timings shown
  in admin. Render free tier still cold-starts after idle (~50s);
  `/api/health` is the light keepalive/prewarm endpoint.

## Problem solved: preventing double bookings

A reservation is only useful if two parties can't hold the same table,
and a prankster can't lock the whole floor for free. Layers:

- **Per-table tracking** — reservations store `table_code`; availability
  returns `taken_tables` per slot, so the UI shows Free/Taken for the
  chosen table, and a same-table/same-slot conflict is rejected
  server-side. Slot capacity (40 covers / 12 tables) is checked inside
  the reservation transaction.
- **Hold-and-release** — a future-date booking starts as a 10-minute
  hold and confirms only when the token is paid. Expired holds are
  swept to `expired`, releasing the table; the server rejects late
  payment on an expired hold even from an old tab, and another guest
  can immediately book the same table/slot. Both paths are covered by
  automated tests (`test_hold_expiry_releases_and_blocks_payment`).
- **Token policy** — token only for table-only future booking (adjusted
  in the bill, excess becomes cafe credit, refunded on cancel ≥2h
  before); table+food takes no token. Bookings open only 7 days ahead —
  enforced on the server, not just the date picker.
- **Verified check-in** — paying the token issues a secret 6-digit PIN
  (stored hashed, shown once). Staff (owner/manager/cashier) verify
  booking reference/phone + PIN at arrival; only then is the token
  locked as credit to that table+phone and auto-deducted from the first
  bill ("Booking token adjusted −₹300"). Someone else sitting at the
  table without the PIN gets no deduction; the PIN dies after one use,
  wrong PINs lock check-in after 5 attempts, and expired/no-show
  bookings (30-minute grace) cannot check in normally — instead staff
  use the late-guest flow: PIN/QR verification (reference + phone when
  no token was paid), real-time free-table list with capacity fit, and
  allotment inside a write transaction (availability re-checked, double
  allotment/redemption impossible, same-table retry idempotent, audit
  row with original/new table, staff and late minutes). The token
  credit locks to the new table+phone; if no table is free the guest is
  waitlisted with the credit explicitly preserved for that day's bill
  or a counter refund, never silently lost.
- **Anti-prank** — verified phone required, one active reservation per
  phone per day, free tier capped at 6 guests and 80% of slot capacity
  (walk-in buffer), rate limits, honeypot, no-show flagging, owner
  suspicious-source view with one-tap cancel.
- **Timezone correctness** — all cafe dates/times are Asia/Kolkata
  regardless of server timezone; past dates and passed same-day slots
  are rejected server-side.

## Table QR tokens

Printed table QRs encode `/order?table=<label>&token=<token>`. The token
is a deterministic HMAC-SHA256 of the table label using
`CAFEFLOW_QR_SECRET`, so admin-printed codes stay valid across restarts,
deploys, and demo SQLite reseeds. The built-in fallback secret is a
public, clearly labelled demo value only. For a real cafe, set a long
random `CAFEFLOW_QR_SECRET` in the server environment (for example Render
Environment) and set `CAFEFLOW_DEMO_MODE=0`. Rotating
`CAFEFLOW_QR_SECRET` intentionally invalidates every previously printed
QR code; reprint table codes from `/admin` after rotation. In demo mode,
a stale link offers **Pick a demo table** recovery; in production the
customer is told to rescan or ask staff.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py --force    # 10,000 synthetic customers
.venv/bin/python app.py --port 8000 # http://127.0.0.1:8000
.venv/bin/python -m unittest discover -s tests   # 139 tests
```

Demo staff logins (fictional; env-overridable, change before real use):
`owner / cafeflow-demo`, `manager / manager-demo`,
`kitchen / kitchen-demo`, `cashier / cashier-demo`.

Login security: 5 failed staff logins in 15 min locks that username+IP
for 15 min (429 + Retry-After; repeat lockouts double, success resets;
generic errors, no user enumeration). Attempts are audit-logged with an
alert banner in the admin Login security card. Staff sessions expire
after 12h (`CAFEFLOW_STAFF_SESSION_HOURS`) and logout/password change
revoke them server-side. With `CAFEFLOW_DEMO_MODE=0`, signing in with a
demo default password blocks admin actions until the password is changed;
also set `CAFEFLOW_COOKIE_SECURE=1` behind HTTPS. Customer OTP wrong-code
attempts share the same lockout.

## Not claimed

A real cafe client, real customers, live WhatsApp campaigns, payments
processed, or revenue — none of that has happened yet. Next production
steps: Postgres + backups, real Razorpay/WhatsApp accounts, POS import,
multi-cafe tenancy.

## AI Data Assistant, AI Banner Designer, Twilio WhatsApp

- **AI Data Assistant** (admin, owner + manager read-only): plain
  English/Hinglish prompt -> allowlisted intent -> fixed parameterized
  read-only query (never raw SQL from user/model, no mutations). Sales,
  entries/transactions, token payments, refunds/credits, bookings,
  no-shows/late guests, top items, repeat/inactive customers, coupon
  redemptions, kitchen orders, staff audit, feedback, customer lookup.
  Phones masked to last 4 (owner phone lookup may unmask). Groq
  (`GROQ_API_KEY`, fast `llama-3.1-8b-instant`, 4s timeout) only picks an
  allowlisted intent; rules fallback is instant. Indexed queries +
  20s aggregate result cache; answer shows intent, date range, query,
  provider, timing, cache.
- **AI Banner Designer** (admin, owner): prompt -> **instant** preview
  (rules + pre-designed pack photo), then async background enrichment
  (Groq copy + Gemini image via `GEMINI_API_KEY`, compressed to
  WebP/JPEG <=1200px) with status polling; identical prompts hit the
  prompt cache (zero new provider calls). Publish requires an
  owner-entered coupon code (never invented) with per-customer/total
  redemption limits; live on homepage + QR ordering via `/api/banner`,
  cached SVG with ETag at `/api/banner/<id>.svg`, auto-expires after
  end date (IST). Version history, unpublish, rollback. Without keys
  or on quota/error, labelled pack-photo fallback — preview never waits.
- **Twilio WhatsApp Sandbox** (free demo, no Facebook): set
  `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_WHATSAPP_FROM=whatsapp:+1...` and
  `WHATSAPP_DEMO_RECIPIENTS=<joined demo number>`. Recipient must join
  the Twilio sandbox from their phone first; sends to anyone not on the
  allowlist are logged `skipped_demo_guard` and never sent. OTP, offer
  campaigns and booking confirmations route through it; without creds
  everything falls back to labelled mock log. Meta Cloud API remains an
  alternative (`WHATSAPP_PROVIDER=meta`).
- **Inbound WhatsApp replies** (`POST /api/whatsapp/inbound`): Twilio
  trial senders reject business-initiated free-form messages (21654,
  template required) and trial accounts can't create templates — but
  when the customer messages first, replies inside the 24h session
  window are free-form. Set this webhook URL in Twilio's Try out
  WhatsApp panel ("When a message comes in"):
  `https://cafeflow-ai.onrender.com/api/whatsapp/inbound`.
  Customer sends MENU / BOOK / OFFER / ORDER / HELP (or just "hi") and
  gets menu highlights, reservation link, live banner/offer coupon (or
  an honest "no live offer"), or QR ordering link as a TwiML reply.
  Requests are validated with `X-Twilio-Signature` when
  `TWILIO_AUTH_TOKEN` is set (403 otherwise); inbound/outbound are
  logged in `message_log` with the phone masked to last 4.
- All keys are server-side env only, never logged or returned;
  `/api/health` and admin status show configured booleans only.

## Production security env (required)

- `SECRET_KEY` — long random value in the host environment (Render:
  generateValue in `render.yaml`). The repo fallback is local-demo only;
  on Render/production the app generates a per-instance secret if unset,
  so cookies forged with the public value are rejected.
- `CAFEFLOW_DEMO_MODE` — defaults OFF on Render/production. The public
  pitch demo sets `=1` explicitly; a real cafe must leave it `0`
  (hides demo login codes/table picker, disables mock payments and
  demo confirm codes, forces demo-password change).
- `CAFEFLOW_QR_SECRET` — long random; rotation invalidates printed QRs.
- `CAFEFLOW_TRUSTED_PROXY_HOPS=1` on Render (rate limits use the
  proxy-appended client IP; spoofed `X-Forwarded-For` prefixes ignored).
