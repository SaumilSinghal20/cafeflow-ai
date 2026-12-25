# CafeFlow AI — Backend Design

One backend serves five faces: website, QR ordering, kitchen display, cashier counter, owner dashboard. This document is the design for the full system; ✅ = already built in the local demo, 🔜 = next phases, 🏭 = production.

---

## 1. Architecture style: modular monolith (not microservices)

```mermaid
flowchart TB
    subgraph CLIENTS["Clients"]
        WEB["Website"]
        QR["QR ordering page"]
        KDS["Kitchen display"]
        CTR["Cashier counter"]
        OWN["Owner dashboard"]
    end
    subgraph SERVER["One backend server"]
        ROUTER["Router + auth + role check"]
        subgraph MODULES["Modules (separate code, one process)"]
            M1["customers"]
            M2["menu"]
            M3["orders"]
            M4["payments"]
            M5["reservations"]
            M6["offers/coupons"]
            M7["feedback"]
            M8["campaigns"]
            M9["ai (prompt box, banner)"]
            M10["chat"]
        end
        JOBS["Background jobs<br/>inactive check · reminders<br/>offer expiry · reports"]
    end
    DB[("One database")]
    EXT["Razorpay · WhatsApp API<br/>image-gen API · POS import 🏭"]
    WEB & QR & KDS & CTR & OWN --> ROUTER
    ROUTER --> MODULES
    MODULES <--> DB
    JOBS <--> DB
    MODULES <--> EXT
```

**Why monolith:** one cafe = tiny load (even 500 orders/day is nothing). Microservices would add cost and failure points for zero benefit. Modules stay separate in code so any piece can be split out later if 100+ cafes join. This is also the honest interview answer: "right-sized architecture."

**Stack:**
- Demo ✅: Python stdlib HTTP server + SQLite, zero dependencies, ₹0.
- Production 🏭: same code shape on FastAPI/Flask (or Node/Express) + PostgreSQL, one small VPS/container, HTTPS via reverse proxy. SQLite→Postgres is a connection-string + minor SQL dialect change because queries are standard parameterised SQL.
- Realtime: polling every 3–5s in demo (kitchen/customer status); WebSockets/SSE in production. Polling is fine at cafe scale and simpler to keep reliable.

---

## 2. Database design

Every table carries `cafe_id` from day one (multi-tenant ready: one deployment can serve many cafes, data isolated by cafe_id in every query).

| Table | Key fields | Notes |
|---|---|---|
| `cafes` | id, name, slug, timings, gst_rate, settings JSON | one row per cafe |
| `staff_users` | id, cafe_id, name, phone/email, password_hash, role (owner/manager/kitchen/cashier) | role decides screen access |
| `customers` ✅ | id, cafe_id, name, phone (unique per cafe), first_visit, last_visit, visit_count, total_spend, offers_consent, preferences JSON (usual item, less sugar, birthday) | phone = identity |
| `menu_categories` / `menu_items` 🔜 | id, cafe_id, name, price_paise, photo, veg, available, prep_minutes, station (kitchen/bar) | single source for website + QR menu |
| `cafe_tables` 🔜 | id, cafe_id, label (T5), seats, qr_token (secret), status | QR encodes table id + token |
| `table_sessions` 🔜 | id, cafe_id, table_id, customer_id, reservation_id nullable, opened_at, closed_at | one sitting; group orders attach here |
| `orders` 🔜 | id, cafe_id, session_id, customer_id, status, payment_status, subtotal/discount/gst/total (paise), coupon_code, estimated_ready_at, placed_at, idempotency_key unique | money always integer paise |
| `order_items` 🔜 | id, order_id, menu_item_id, name_snapshot, price_snapshot, qty, notes, customer_id (group tag) | snapshot: menu price changes never rewrite old bills |
| `payments` 🔜 | id, cafe_id, order_id, method (upi/card/cash), amount_paise, status, gateway_txn_id, marked_by_staff_id, created_at | cash rows record which staff marked them |
| `reservations` ✅ | id, cafe_id, customer_id, date, slot, guests, status, confirmation_code | slot capacity checked in transaction |
| `offers` ✅ | id, cafe_id, title, discount_type/value, coupon_code (owner-created, unique), valid_from/to, per_customer_limit, total_limit, eligible_segment, banner_url | code never auto-generated — enforced in service layer |
| `redemptions` ✅ | id, offer_id, customer_id, order_id, redeemed_at | eligibility + limits checked here |
| `feedback` ✅ | id, cafe_id, customer_id, order_id nullable, rating, comment, created_at | low rating → owner alert flag |
| `campaigns` / `campaign_messages` ✅ | id, cafe_id, offer_id, segment_rule, channel, status, sent_count | mock log now, WhatsApp API later |
| `chat_messages` ✅ | id, cafe_id, customer_id nullable, question, answer, handoff flag | |
| `audit_log` 🏭 | id, cafe_id, actor, action, entity, before/after, at | refunds, price changes, cash marks |

**Indexes that matter:** `customers(cafe_id, phone)`, `customers(cafe_id, last_visit)` (inactive query), `orders(cafe_id, status, placed_at)` (kitchen queue), `orders(session_id)`, `reservations(cafe_id, date, slot)`, `offers(cafe_id, coupon_code)`.

---

## 3. API design (REST, JSON)

Public / customer:
```
GET  /api/cafe                     cafe info, timings, live offers
GET  /api/menu                     categories + available items
POST /api/reservations             book table (capacity check)
POST /api/feedback                 rating + comment
POST /api/chat                     auto-reply / handoff
POST /api/order/session            QR scan: table token + name + phone → session + customer recognised?
GET  /api/order/menu               same menu, ordering view (+ personal usual/offer)
POST /api/orders                   place order (idempotency key, coupon validation, totals, wait estimate)
GET  /api/orders/:id/status        live status + waiting time (poll)
POST /api/orders/:id/items         add round 2 items to same session
POST /api/orders/:id/pay           start online payment → gateway order id
POST /api/payments/webhook         Razorpay webhook (signature verified) 🏭
```

Staff (login + role):
```
POST /api/auth/login               staff login → session token
GET  /api/kitchen/orders           queue (kitchen role)
POST /api/kitchen/orders/:id/accept|preparing|ready|served
GET  /api/counter/bills            unpaid bills (cashier role)
POST /api/counter/bills/:id/cash   mark cash received → receipt
GET  /api/owner/metrics            today sales/orders/rating/inactive
GET  /api/owner/tables             live tables map
GET  /api/owner/customers          search, segments, inactive list
POST /api/owner/prompt             AI prompt box query
POST /api/owner/offers/banner      prompt + OWNER coupon code → banner draft
POST /api/owner/offers/publish     publish (blocked without owner code ✅)
POST /api/owner/campaigns          win-back campaign (owner code required ✅)
PUT  /api/owner/menu/:id           price/availability (updates website + QR)
POST /api/owner/refunds            owner-only refund 🏭
```

Rules: server computes all money (never trust client totals); every staff endpoint checks role; every query filters `cafe_id`; errors return `{error: "..."}` with proper HTTP codes (400 validation, 401 login, 403 role, 409 conflict/full slot).

---

## 4. Core logic

**Order placement (one transaction):** validate table token → find/create customer by phone → check items available → snapshot prices → validate coupon (exists, active, eligible customer, limits) → compute subtotal/discount/GST/total in paise → estimate wait → insert order + items → payment_status = pending; if prepaid online, kitchen fires only after webhook confirms; if cash, staff accept fires kitchen.

**Waiting-time engine 🔜:** `estimate = queue_load_minutes ÷ parallel_stations + max(prep_minutes of items)`, queue load = sum of prep minutes of accepted/preparing orders. Returned as a range (±3 min), locked/updated on kitchen accept; actual prep durations recorded to tune item prep times.

**State machines:** order `placed → accepted → preparing → ready → served → closed` (+ cancelled rules); payment `pending → paid / failed → retry`, `paid → refunded` (owner only). Illegal transitions rejected server-side.

**Idempotency:** client sends a UUID per order attempt; duplicate submit returns the original order instead of creating two.

**AI layer ✅→🏭:** prompt box = intent parser → fixed parameterised read-only queries (never raw text-to-SQL); banner = parse offer → require owner coupon code → render exact-text overlay. Production swaps parser for LLM tool-calling with the same fixed query tools and the same owner-code rule in code, not in the prompt.

**Background jobs:** daily inactive segmentation, reservation reminders, offer auto-expiry, feedback request after served, dead-hours prediction (weekly), daily sales summary to owner. Cron-style scheduler in-process for demo; proper queue only if scale demands.

---

## 5. Auth & security

- Staff: password hashed (bcrypt/argon2 🏭), session token/JWT, role-based access (owner/manager/kitchen/cashier).
- Customers: no password — phone + table token for ordering; OTP only if abuse appears (friction kills ordering). Optional OTP for loyalty account later.
- QR token: unguessable per table, rotatable by owner if leaked.
- Secrets (Razorpay/WhatsApp/AI keys) server-side env only, never in browser.
- Webhook signature verification; rate limits on public POSTs; input validation everywhere; audit log for money actions.
- Privacy: consent flag for offers, opt-out honoured in campaigns, customer data export/delete on request (DPDP basics).

---

## 6. Integrations 🏭

| Service | How | Fallback |
|---|---|---|
| Razorpay | create gateway order → checkout → webhook confirms → mark paid | pay at counter (cash/UPI QR) |
| WhatsApp Business API | template messages: confirmation, reminder, win-back, receipt | SMS / in-page status |
| Image generation | banner background per prompt, text overlaid by code | template backgrounds (demo) |
| POS/billing | API/webhook if available, else daily CSV import of visits | QR/reservation data only |
| Google reviews | link after 4–5★ feedback | — |

---

## 7. Deployment & scaling path

1. **Demo ✅:** laptop/local, SQLite, ₹0.
2. **First cafe 🏭:** one small VPS/container + PostgreSQL + domain + HTTPS + daily DB backups. ~₹600–1,500/month infra.
3. **5–20 cafes:** same server, multi-tenant by `cafe_id`; add Redis only if polling/queues need it; object storage for menu/banner images.
4. **100+ cafes:** split background jobs, read replica, CDN for website/menu images. Still one codebase.

Monitoring: health endpoint, error logs, uptime check, daily backup verification. A cafe system must never lose a paid order — payments webhook + audit log are the safety net.

---

## 8. Code structure (current → grown)

```
cafeflow-ai/
  app.py            HTTP server + routing
  core.py           business logic (split into modules as it grows:
                    customers.py, orders.py, payments.py, offers.py, ai.py)
  seed.py           synthetic data (10,000 customers)
  static/           website, order, kitchen, counter, owner pages
  tests/            unit + flow tests (22 passing ✅)
  data/             SQLite DB (demo)
  FLOW_DIAGRAMS.md  product flows
  BACKEND_DESIGN.md this file
```
