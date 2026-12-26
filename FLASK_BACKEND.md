# CafeFlow AI — Flask Backend: Deep Analysis & Architecture

Status: B1 (Flask migration) + B2 (QR order engine APIs) + B3 (QR/kitchen/counter frontend) implemented Dec 2026.
Companion docs: `BACKEND_DESIGN.md` (product/system design), `FLOW_DIAGRAMS.md`
(user flows, USP, deposit policy, theme packs). This file is the *engineering*
record: why Flask, why this shape, what each file does, and how to explain it.

---

## 1. Current-state audit (pre-Flask)

### What was already good — keep, don't rewrite

`core.py` (668 lines) is a clean **service layer** even though it wasn't called
that: pure-ish functions taking a DB connection, raising typed errors
(`SlotFullError`, `CouponRequiredError`, `RedemptionError`), no HTTP knowledge.

- **Owner-only coupon rule** enforced in one place (`_require_owner_coupon`),
  called by every publish/campaign path. No code path invents a code.
- **Reservation capacity** checked against aggregates (40 covers / 12 tables
  per slot) before insert; full slot → `SlotFullError` → HTTP 409.
- **Safe prompt box**: intent parser → fixed parameterised read-only queries.
  User text never becomes SQL.
- **Redemption rules**: expiry, per-customer limit, private-offer eligibility
  by phone — all server-side.
- **Parameterised SQL everywhere** (`?` placeholders) — no injection surface.
- 22 unit tests over this logic; deterministic synthetic seed (10,000 customers).

Verdict: the business logic is the asset. A framework migration that rewrites
it would be risk without reward. **Strangler migration**: Flask replaces only
the HTTP shell (`app.py`'s hand-rolled handler); `core.py` functions are called
unchanged from blueprints. New order logic goes in a sibling service module
(`orders.py`) in the same style.

### What stdlib `http.server` lacked

| Gap | Consequence |
|---|---|
| Hand-rolled routing (`if path == ...` chains) | Every new endpoint = more branching; no URL converters, no method routing (405s), easy to shadow a route |
| In-memory `SESSIONS` set | Sessions die on restart, don't work across gunicorn workers, no expiry/signing |
| No request context / `g` | DB connection opened/closed manually per handler; easy to leak |
| No validation helpers | `read_json` silently returns `{}` on bad JSON — malformed input looks like empty input |
| ThreadingHTTPServer | Fine for demo; no production WSGI server, no worker management, no graceful timeouts |
| No error handlers | Unhandled exception = dropped connection / HTML traceback, not JSON |
| No config system | Env vars read ad hoc at import time |
| No logging structure | `print` per request |
| Concurrency | SQLite default journal + no `busy_timeout`: parallel writes can throw `database is locked` |

None of these mattered for a zero-dependency demo. All of them matter the
moment QR orders, kitchen screens and payments arrive — that's the trigger
for Flask, not fashion.

### Why Flask (and not FastAPI/Django)

- **Saumil is learning Flask part-by-part**; the codebase should teach the
  framework he is studying (routing → blueprints → sessions → factory).
- Sync, simple, batteries-included-enough: sessions, signed cookies, static
  files, test client, error handlers — without Django's ORM/admin weight or
  FastAPI's async/pydantic layer that this workload doesn't need.
- Cafe load is tiny (even 500 orders/day ≈ 0.01 req/s average). Framework
  performance is irrelevant; clarity and deployability decide.
- Interview story is honest: "stdlib demo → Flask when routing/auth/orders
  outgrew hand-rolled HTTP; service layer untouched."

---

## 2. Target architecture

Modular monolith (per `BACKEND_DESIGN.md` §1 — no microservices at cafe scale).

```
cafeflow-ai/
  app.py                  entrypoint: app = create_app(); `python3 app.py` for local
  cafeflow/               Flask package
    __init__.py           create_app() factory: config, DB init, blueprint registration,
                          error handlers, request logging, auto-seed
    config.py             env-driven config (PORT, SECRET_KEY, DB path, GST, owner creds)
    db.py                 get_db() per-request connection on flask.g; WAL + busy_timeout
    auth.py               owner_required decorator, login rate limit, password check
    errors.py             JSON error envelope helpers + ApiError
    blueprints/
      public.py           /, static, /api/health, /api/cafe, /api/offers,
                          /api/availability, reservations, feedback, chat, redeem
      owner.py            login/logout, metrics, reservations, feedback, inactive,
                          messages, ask, banners, campaigns, orders summary, tables
      orders.py           QR ordering: menu, session, place order, status
      kitchen.py          kitchen queue + state transitions + counter cash mark
  core.py                 EXISTING service layer (reservations/offers/campaigns/prompt/chat)
  orders.py               NEW service layer (tables, sessions, orders, payments, wait engine)
  seed.py                 synthetic seed (unchanged; also ensures order schema via orders.py)
  static/                 existing frontend, served unchanged
  tests/                  22 core tests + Flask test_client API/order tests
  requirements.txt        Flask + gunicorn, pinned
  render.yaml             pip install build, gunicorn start
```

**Request flow:** blueprint (parse/validate input, auth) → service function in
`core.py`/`orders.py` (business rules, SQL) → dict result → `jsonify`.
Blueprints never contain business rules; services never import Flask.
That boundary is what made the migration safe and keeps services unit-testable
without HTTP.

### App factory — why

`create_app(config_overrides)` lets tests build an app against a temp DB,
lets gunicorn import `app:app`, and avoids import-time side effects
(auto-seed happens inside the factory, once). This is *the* Flask pattern
interviewers ask about.

### DB layer decision: raw `sqlite3` now, SQLAlchemy later (defended)

| Criterion | Raw sqlite3 (chosen) | SQLAlchemy |
|---|---|---|
| Existing code | `core.py` SQL reused verbatim | Rewrite every query as ORM/Core — high regression risk |
| Learning | Saumil sees real SQL, indexes, transactions — defensible in interviews | ORM magic hides SQL; harder to explain *why* a query is slow |
| Schema size | ~13 tables, simple joins | ORM pays off at 50+ tables / complex relations |
| Postgres migration | Change connect() + `?`→`%s` placeholders + a few dialect bits; queries already standard SQL | Dialect handled for you; migrations via Alembic |
| Migrations | `CREATE TABLE IF NOT EXISTS` + additive changes; manual but visible | Alembic — proper, but another tool to learn now |
| Render free tier | SQLite file, zero config (reseeds on restart — demo caveat) | Same SQLite underneath; no benefit until Postgres |

Decision: **raw sqlite3 with a thin repository style** — all SQL lives in
service modules, connections come from `db.get_db()`, rows are dicts.
Revisit SQLAlchemy+Alembic when (a) Postgres lands for a paying cafe, or
(b) schema changes need real migrations. That is a *sequenced* decision,
not ignorance of ORMs — say exactly that in interviews.

SQLite hardening applied: `PRAGMA journal_mode=WAL` (readers don't block the
writer), `busy_timeout=5000`, `foreign_keys=ON`, one connection per request
closed via `teardown_appcontext`. Write transactions for order placement use
`BEGIN IMMEDIATE` so idempotency + coupon-limit checks can't race.

### Config via environment

`PORT`, `SECRET_KEY`, `CAFEFLOW_DB_PATH`, `CAFEFLOW_OWNER_USER`,
`CAFEFLOW_OWNER_PASSWORD` (or `CAFEFLOW_OWNER_PASSWORD_HASH`, werkzeug hash —
preferred), `CAFEFLOW_GST_RATE` (default 0.05). `SECRET_KEY` falls back to a
clearly-labelled demo value so the free demo boots with zero setup; production
must set it (sessions are signed with it).

### Error envelope

All API errors: `{"error": "human message"}` with correct status
(400 validation, 401 login, 404, 409 conflict/full/invalid transition,
429 rate limit, 500 generic — details logged, never leaked).
Existing frontend only reads `error`, so shapes stay compatible.

### Auth & security

- Owner login → Flask **signed-cookie session** (`cafeflow_session`,
  HttpOnly, SameSite=Lax). Works across gunicorn workers and restarts
  (unlike the old in-memory set). Demo credentials remain `owner/cafeflow-demo`
  unless env overrides; password compared with `hmac.compare_digest`, or
  `check_password_hash` when a hash env var is provided.
- **CSRF stance:** JSON APIs + SameSite=Lax cookie. A cross-site form post
  cannot set `Content-Type: application/json` without a CORS preflight, and
  Lax withholds the cookie on cross-site POSTs. Acceptable for this API shape;
  add token CSRF (Flask-WTF) if cookie-authenticated *form* posts ever appear.
- **Rate limiting:** in-memory limiter on login (per IP). Honest limit:
  per-worker memory; production → Flask-Limiter + Redis. Public POSTs get
  validation + size caps now, real limits with Redis later.
- **Input validation** in blueprints: types, ranges, lengths; services
  re-validate business rules (defence in depth — services are also called
  from tests/jobs).
- Table QR tokens: random per table (`secrets.token_urlsafe`), stored in DB,
  visible only via owner-authenticated `GET /api/owner/tables` for QR printing.
  Rotatable later; on Render free tier they change when DB reseeds (demo caveat).
- Order status endpoint requires the `session_id` that placed the order —
  sequential order ids alone don't leak other tables' bills.
- Secrets only via env; nothing secret in the repo (demo login is documented
  as demo-only, fictional cafe).

### Money, idempotency, state machines

- **Money is integer paise** in all new order tables. Rupees only at the
  display edge (`total_rupees` convenience field). Floats never touch money.
- **Server computes totals**: subtotal from DB menu prices (snapshotted into
  `order_items`), coupon discount on eligible items only, GST 5% on the
  discounted subtotal (configurable), rounded to paise.
- **Idempotency:** client sends `idempotency_key` (UUID per checkout attempt);
  unique column; replay returns the original order (HTTP 200,
  `idempotent_replay: true`) instead of double-firing the kitchen.
- **Order state machine:** `placed → accepted → preparing → ready → served
  → closed`, `placed → cancelled`. Illegal jumps → 409. Payment status is a
  separate axis (`pending → paid`, mock online auto-paid, cash pending until
  counter marks it). Online-paid orders auto-accept into the kitchen queue;
  cash orders wait in `placed` for staff accept (fake-order protection).
- **Waiting-time engine:** `estimate = ceil(queue_load / parallel_stations)
  + longest prep in this order`, queue_load = sum of longest-prep per
  accepted/preparing order, 2 parallel stations; shown as ±3 min range.
  Actuals recorded via transition timestamps to tune prep times later.

### Background jobs (plan, not B1/B2)

Demo: none needed (expiry computed on read). Production: APScheduler or a
cron hitting management commands — inactive segmentation, reservation
reminders, offer expiry, daily owner summary. A queue (RQ/Celery+Redis)
only when WhatsApp volume demands it. Don't buy infrastructure before load.

### Testing strategy

- Keep 22 `core.py` unit tests untouched — they prove the strangler migration
  didn't change behaviour.
- New API tests via Flask `test_client` against a temp seeded DB: auth gates,
  409 slot-full, 400 owner-only coupon, order totals/GST/discount maths,
  idempotent replay, cash vs online flow, kitchen transitions + invalid
  transition 409, waiting estimate, session customer recognition.
- Run: `.venv/bin/python -m unittest discover -s tests -v`

### Deployment

- `requirements.txt`: `Flask==3.1.3`, `gunicorn==27.0.1` (pinned; transitive
  deps resolved by pip).
- Render: build `pip install -r requirements.txt`,
  start `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4
  --timeout 120`. `render.yaml` carries this; if the dashboard service was
  created manually, its Build/Start commands must match (Blueprint sync or
  manual edit — see report).
- Free-tier caveats (unchanged): cold start ~50s after idle; SQLite file is
  ephemeral — DB reseeds synthetic data on restart, table tokens rotate.
  Fine for demo, **not** for a paying cafe.
- Postgres path (first cafe): Render Postgres or Neon free tier →
  `DATABASE_URL`, swap `db.py` connect + placeholders, keep services.
  ~half-day job because SQL is standard and isolated.

### Scaling path

1. Demo: Render free, SQLite, 2 gunicorn workers.
2. First cafe: paid instance/VPS + Postgres + backups + domain/HTTPS +
   real `SECRET_KEY` + hashed owner password + staff roles.
3. 5–20 cafes: multi-tenant `cafe_id` columns (designed in BACKEND_DESIGN),
   Redis for rate limits/jobs, object storage for images.
4. 100+: split jobs, read replica, CDN. Still one codebase, still a monolith
   until a module proves it needs independence.

---

## 3. API map

### Existing (behaviour-preserved in B1)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/` + static | — | Website (unchanged frontend) |
| GET | `/api/health` | — | Liveness + customer count |
| GET | `/api/cafe` | — | Cafe info, menu, live offers, time slots |
| GET | `/api/offers` | — | Live public offers |
| GET | `/api/availability?date=` | — | Slot covers/tables left |
| POST | `/api/reservations` | — | Book table (409 when slot full) |
| POST | `/api/feedback` | — | Rating + comment |
| POST | `/api/chat` | — | FAQ auto-reply |
| POST | `/api/redeem` | — | Redeem owner coupon (eligibility/limits) |
| POST | `/api/owner/login` / `logout` | — | Owner session |
| GET | `/api/owner/metrics` | owner | Dashboard metrics |
| GET | `/api/owner/reservations` | owner | Recent reservations |
| GET | `/api/owner/feedback` | owner | Recent feedback |
| GET | `/api/owner/inactive` | owner | Inactive segment |
| GET | `/api/owner/messages` | owner | Mock WhatsApp log |
| POST | `/api/owner/ask` | owner | Prompt box (read-only intents) |
| POST | `/api/owner/banners/parse` | owner | Parse offer prompt |
| POST | `/api/owner/banners/publish` | owner | Publish banner (400 without owner code) |
| POST | `/api/owner/campaigns` | owner | Win-back campaign (owner code required) |

### New in B2 (QR order engine)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/order/menu` | — | Orderable menu (paise, prep time, availability) |
| POST | `/api/order/session` | table token | QR scan: table + name + phone → session, customer recognised (Mehmaan Memory seed: returning flag, visit count, usual item) |
| POST | `/api/order/orders` | session | Place order: items, optional owner coupon, server totals+GST, idempotency key, `online_mock` (auto-paid→kitchen) or `cash_counter` (pending staff accept) |
| GET | `/api/order/orders/<id>/status?session_id=` | session | Live status + waiting-time range |
| GET | `/api/kitchen/orders` | owner* | Kitchen queue, oldest first, items/notes/payment badge |
| POST | `/api/kitchen/orders/<id>/accept` | owner* | placed → accepted (cash orders) |
| POST | `/api/kitchen/orders/<id>/preparing` | owner* | accepted → preparing |
| POST | `/api/kitchen/orders/<id>/ready` | owner* | preparing → ready |
| POST | `/api/kitchen/orders/<id>/served` | owner* | ready → served (updates customer memory) |
| POST | `/api/kitchen/orders/<id>/close` | owner* | served → closed (requires paid) |
| POST | `/api/kitchen/orders/<id>/cancel` | owner* | placed → cancelled |
| POST | `/api/counter/orders/<id>/cash` | owner* | Mark cash received → payment paid |
| GET | `/api/owner/orders` | owner | Today: counts by status, paid revenue, pending cash, recent orders |
| GET | `/api/owner/tables` | owner | 12 floor-plan tables + QR tokens (for printing) |

\* Demo reuses the owner session for kitchen/counter. Role split
(owner/manager/kitchen/cashier with `staff_users`) is B4 — the decorator
is the single place that change lands.

### New tables (B2)

`menu_items` (seeded from `core.MENU` + `prep_time_min`, `available`,
`price_paise`), `cafe_tables` (12 floor-plan tables W1–W3, C1–C2, S1–S3,
G1, B1–B3 + secret token), `table_sessions`, `orders`, `order_items`
(price/name snapshots), `payments` (mock online / cash rows).

---

## 4. Roadmap B1–B5

- **B1 ✅ Flask migration** — factory, blueprints, sessions, gunicorn,
  behaviour preserved, tests green.
- **B2 ✅ Order engine APIs** — tables/sessions/orders/kitchen/counter,
  idempotency, wait engine, mock payments.
- **B3 ✅ QR + kitchen frontend** — `/order` (QR/demo-picker → session with
  welcome-back + usual item → menu/cart/notes/coupon/GST → mock-online or
  cash → live status + waiting range + silent service buttons), `/kitchen`
  KDS (beep, age/delay, payment badges, service strip), `/counter` (cash
  pending, mark received, today's cash, receipt), owner orders panel +
  printable QR sheet (vendored MIT qrcodejs) + suspicious panel. New APIs:
  `GET /api/order/demo-tables` (DEMO_MODE-gated, 404 when off),
  `POST /api/order/service-request`, `GET /api/kitchen/service-requests`,
  `POST /api/kitchen/service-requests/<id>/resolve`,
  `GET /api/counter/orders`; order-menu images are Pexels CDN URLs.
  48 tests pass.
  Customer auth added same pass: phone + 6-digit code (`customer_auth.py`,
  salted-hash at rest, 5-min expiry, 5 attempts, rate limits, mock WhatsApp
  log, `demo_code` only when DEMO_MODE), signed session keys separate from
  owner, reservations require verified phone (401 `auth_required`) and
  confirm immediately, my-reservations/cancel isolation, my-orders by
  phone, consent toggle. Cafe timezone Asia/Kolkata everywhere
  (`core.today()/cafe_now()`) — Render runs UTC, which previously let a
  past IST date book at 3 AM IST. 60 tests pass.
- **B4 ✅ Staff roles + payments + themes + dead-hours** — `staff_users`
  (werkzeug hashes, owner/manager/kitchen/cashier role matrix, 401/403
  tested), Razorpay env-gated checkout + HMAC verify + deduped webhook +
  owner refunds (mock unchanged without keys), festival theme packs by
  owner prompt (preview -> owner coupon -> activate -> auto-revert IST),
  Dead-Hours Filler v1 (occupancy grid, consent segment, owner-approved
  campaign), WhatsApp provider abstraction (mock default, Cloud API
  env-gated). 76 tests pass.
- **B5 Production hardening** — Postgres, backups, rate-limit Redis,
  deposit policy (FLOW_DIAGRAMS §20), monitoring, audit log.

---

## 5. How to explain / learn this codebase (for Saumil)

Read in this order; each file teaches one Flask concept:

1. `app.py` — entrypoint. `app = create_app()` is what gunicorn runs.
2. `cafeflow/__init__.py` — **app factory**: config, registering blueprints,
   error handlers. Interview line: "factory pattern so tests can build
   isolated apps."
3. `cafeflow/config.py` — config from environment, 12-factor style.
4. `cafeflow/db.py` — **request context**: `flask.g` holds one DB connection
   per request; `teardown_appcontext` closes it. No global connection.
5. `cafeflow/blueprints/public.py` — **routing + blueprints**: `@bp.get`,
   `request.get_json()`, `jsonify`, status codes.
6. `cafeflow/auth.py` — **sessions + decorators**: `session["owner"]`,
   `@owner_required` wraps views; signed cookie, HttpOnly, SameSite.
7. `core.py` — service layer (pre-Flask). Blueprints call it; it knows
   nothing about HTTP. "Strangler migration — framework changed, business
   logic didn't."
8. `orders.py` — transactions (`BEGIN IMMEDIATE`), idempotency, state
   machine dict, money in paise, wait-time formula.
9. `tests/test_api.py` — **test_client**: full HTTP tests without a server.

Concepts to be able to say out loud: WSGI (gunicorn runs the Flask app),
blueprint vs module, session cookie signing, why money is integer paise,
idempotency keys, state machines, why raw SQL now / ORM later, why a
modular monolith beats microservices at cafe scale, SQLite WAL + busy
timeout, CSRF + SameSite for JSON APIs.

Honest limits to state if asked: documented demo staff passwords,
mock payments/WhatsApp unless env keys are set, SQLite reseeds on Render free tier,
rule-based "AI" parser, synthetic data. Never claim a real client/revenue.

---

## 6. Anti-prank reservation abuse (defence in depth)

Threat: someone books every table on the free (no-payment) tier with fake
names/phones, cafe turns away real guests, prankster never shows. No single
control stops this; layers make it slow, bounded, visible and reversible.

| Layer | Implemented (B1/B2) | Production upgrade |
|---|---|---|
| Per-phone limit | Max 1 active reservation per phone per day, any slot (`ReservationLimitError` → 409) | Same + device fingerprint |
| Free-tier party cap | >6 guests → 402 deposit required (₹500 token, adjusted in bill) or owner approval | Razorpay token payment link |
| Hold-and-confirm | Free booking = 10-min HOLD; confirmed only with 6-digit code sent to phone; unconfirmed holds auto-expire (lazy expiry on read/write) and release capacity + the phone. Demo: code in mock WhatsApp log + labelled `demo_confirm_code` in response so UX stays frictionless | Real WhatsApp/SMS OTP; code **never** returned in API response |
| Walk-in buffer | Free bookings capped at 80% of slot covers/tables; last 20% only for walk-ins / deposit-paid / owner-entered | Owner-tunable per slot/day |
| Large-party cap | Max 2 parties of 5+ per slot | Same |
| Velocity | Per-IP (10/hr) + per-phone (5/hr) reservation rate limits, login/chat/order limits, honeypot field, form timing check (<2s = bot) | Flask-Limiter + Redis, CAPTCHA (Turnstile/hCaptcha) after threshold, IP reputation |
| Reputation | `no_show_count` + `prank_flag` on customer; 2 no-shows or owner flag → deposit required for future bookings (402) | Shared blocklist across cafes (with consent/legal review) |
| Owner visibility | `GET /api/owner/reservations/suspicious` (phones with expired holds/no-shows/cancels, IPs booking for many phones), `POST .../cancel-source` one-tap cancel-all + flag, `POST .../<id>/no-show` | Dashboard alert banner + WhatsApp alert to owner |
| Deposit escalation | Party>6, flagged phone → token now; peak rule (weekend evening 5+) implemented behind `CAFEFLOW_PEAK_DEPOSIT` flag, off in demo | Turn peak rule on; token auto-adjusted/refunded per FLOW_DIAGRAMS §20 policy |

Worst case after these layers: a prankster with many phone numbers can hold
at most 80% of one slot for 10 minutes per number, must confirm each hold
with a code sent to that number (production), and leaves a phone/IP trail
the owner can cancel in one tap. Walk-ins always keep 20%.

New endpoints: `POST /api/reservations/<id>/confirm`,
`GET /api/owner/reservations/suspicious`,
`POST /api/owner/reservations/<id>/no-show`,
`POST /api/owner/reservations/cancel-source`.
Reservation create now returns `status: "hold"` + `hold_expires_at`
(+ demo-only `demo_confirm_code`); frontend auto-confirms in demo.

## Final frontend phase

- `/admin` route serves the owner dashboard; public index/app.js contain no
  owner panel or owner API calls. Auth audit: all 14 owner + 6 kitchen/counter
  endpoints carry `@owner_required` (login/logout open by design); tests assert
  401 unauthenticated and with a customer session for every one.
- Public section order enforced by test: floor, reserve, signature, menu,
  gallery, offers, feedback, contact.
