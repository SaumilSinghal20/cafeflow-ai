# CafeFlow AI — Complete Flow Diagrams

Status key: ✅ built in local demo · 🔜 planned next · 🏭 production version

The whole idea in one line: **one system for the cafe's website, QR table ordering, kitchen, payments, reservations, feedback, offers and customer win-back — all visible to the owner in one dashboard, with an AI prompt box on top.**

---

## 1. The whole system at a glance

```mermaid
flowchart TB
    subgraph CUSTOMER["Customer side"]
        WEB["🌐 Cafe website<br/>menu · offers · gallery"]
        QR["📱 QR code on table<br/>scan to order"]
        CHAT["💬 Chat / WhatsApp<br/>auto-replies"]
    end

    subgraph CORE["CafeFlow core (one backend + one database)"]
        API["API server"]
        DB[("Database<br/>customers · orders · reservations<br/>feedback · offers · payments")]
        AI["AI layer<br/>owner prompt box · banner generator<br/>inactive detection"]
        AUTO["Automation engine<br/>reminders · win-back offers<br/>feedback requests"]
    end

    subgraph STAFF["Cafe side"]
        KDS["👨‍🍳 Kitchen display<br/>phone / tablet / TV"]
        OWNER["🧑‍💼 Owner dashboard<br/>everything + AI prompt"]
        CASH["💵 Counter / cashier<br/>cash payments"]
    end

    subgraph OUT["Outside services (production)"]
        PAY["Razorpay<br/>UPI · cards · netbanking"]
        WA["WhatsApp Business API"]
        ADS["Instagram / Google ads<br/>(owner-approved budget)"]
    end

    WEB --> API
    QR --> API
    CHAT --> API
    API <--> DB
    AI <--> DB
    AUTO <--> DB
    API --> KDS
    KDS --> API
    OWNER <--> API
    CASH <--> API
    API <--> PAY
    AUTO --> WA
    AI --> ADS
```

**One database is the key idea.** Whether a customer books a table, orders by QR, pays cash, or gives feedback — it all lands in the same customer record. That is what makes "who has not visited in 45 days?" answerable.

---

## 2. QR ordering — customer journey 🔜

Each table gets its own printed QR. The QR contains the table number + a secret token, so orders can only come from that table's QR (not from someone at home faking orders).

```mermaid
flowchart TD
    A["Customer sits at Table 5"] --> B["Scans QR on table"]
    B --> C["Ordering page opens<br/>Table 5 already selected"]
    C --> D["Enters name + phone number<br/>(+ optional tick: send me offers)"]
    D --> E{"Known customer?<br/>(phone in database)"}
    E -->|Yes| F["Welcome back, name!<br/>Usual order + personal offer shown"]
    E -->|No| G["New customer record created"]
    F --> H["Browse live menu<br/>photos · prices · veg/non-veg · available only"]
    G --> H
    H --> I["Add items to cart<br/>quantity · spice level · notes<br/>'less sugar', 'no onion'"]
    I --> J["Apply coupon code<br/>(owner-created codes only)"]
    J --> K["Bill preview<br/>items + GST - discount = total"]
    K --> L{"How to pay?"}
    L -->|Pay now online| M["UPI / card / netbanking / wallet<br/>via Razorpay"]
    L -->|Pay at counter| N["Cash / card / UPI at counter<br/>payment marked PENDING"]
    M --> O["Order confirmed<br/>Order ID + estimated waiting time shown"]
    N --> O
    O --> P["Live status page<br/>Accepted → Preparing → Ready → Served"]
    P --> Q["Add more items anytime<br/>same table bill keeps growing"]
    Q --> R["Final bill · pay balance if pending"]
    R --> S["Feedback request<br/>rating + comment"]
    S --> T["Visit saved to customer record<br/>inactive timer resets to zero"]
```

Customer sees at all times: order ID, items, total, payment status, **estimated waiting time**, and live status. No app download — it opens in the phone browser.

---

## 3. Kitchen flow (KDS — Kitchen Display System) 🔜

A phone, tablet or TV in the kitchen running one screen. No printer needed (printer can be added as backup).

```mermaid
flowchart TD
    A["New order arrives"] --> B["🔔 Sound alert + order card pops up<br/>Table 5 · items · notes · time"]
    B --> C{"Payment check"}
    C -->|Paid online| D["Auto-accepted<br/>goes straight to kitchen queue"]
    C -->|Cash / pay later| E["Staff taps ACCEPT<br/>(prevents fake orders)"]
    D --> F["Kitchen taps PREPARING<br/>customer sees status change + waiting time"]
    E --> F
    F --> G["Cooking... timer running on card<br/>card turns amber if taking too long"]
    G --> H["Kitchen taps READY"]
    H --> I["Waiter notified<br/>customer page shows READY"]
    I --> J["Served at table → tap SERVED"]
    J --> K["Order closed<br/>prep time saved for future estimates"]
```

Kitchen card shows: table number (big), items with quantities, customer notes highlighted, order age timer, payment badge (PAID / CASH PENDING). Oldest order always on top.

---

## 4. Waiting-time estimation 🔜

Never show a fake exact number. Show a range, and update it when the kitchen accepts.

```mermaid
flowchart LR
    A["Each menu item has<br/>base prep time<br/>coffee 4 min · pasta 15 min"] --> D["Estimate engine"]
    B["Current kitchen queue<br/>orders waiting + items in each"] --> D
    C["Kitchen capacity<br/>how many orders cook in parallel"] --> D
    D --> E["Customer sees:<br/>'Ready in approx 12–18 min'"]
    E --> F["Kitchen accepts →<br/>estimate locks / updates"]
    F --> G["Actual prep time recorded<br/>estimates get smarter over time"]
```

Simple formula for v1: `waiting = (queue load ÷ parallel capacity) + longest item prep time in this order`, shown as a ±3 minute range.

---

## 5. Payment flow 🔜 (cash always available)

Order status and payment status are tracked **separately** — an order can be "Served" but "Payment pending" (cash), or "Preparing" and "Paid" (online).

```mermaid
flowchart TD
    A["Customer confirms order"] --> B{"Payment choice"}
    B -->|Pay now| C["Razorpay checkout<br/>UPI · GPay/PhonePe/Paytm<br/>cards · netbanking · wallets"]
    C --> D{"Payment result"}
    D -->|Success| E["Payment = PAID<br/>order auto-sent to kitchen"]
    D -->|Failed / cancelled| F["Order held<br/>'Retry payment' or 'Pay at counter'"]
    F --> B
    B -->|Pay at counter| G["Payment = PENDING<br/>staff accepts order"]
    G --> H["Customer pays cash / card / UPI<br/>at counter anytime"]
    H --> I["Cashier marks PAID in dashboard<br/>receipt on WhatsApp / screen"]
    E --> J["Bill closed"]
    I --> J
    J --> K["Owner dashboard: today's sales<br/>split by UPI / card / cash"]
```

Rules: refunds only from owner dashboard; every payment has a transaction ID; cash entries show which staff member marked them (no silent leakage).

---

## 6. Owner dashboard — everything in one place ✅ + 🔜

```mermaid
flowchart TB
    OWNER["🧑‍💼 Owner logs in"] --> HOME["Home: today at a glance<br/>sales · orders · reservations<br/>avg rating · inactive customers"]
    HOME --> TABLES["🪑 Live tables map<br/>which table ordered what,<br/>waiting how long, paid or not"]
    HOME --> ORDERS["🧾 Orders<br/>live + history, search by<br/>name / phone / table"]
    HOME --> RES["📅 Reservations ✅<br/>today + upcoming"]
    HOME --> CUST["👥 Customers ✅<br/>10,000+ records, visit history,<br/>spend, favourite items"]
    HOME --> FEED["⭐ Feedback ✅<br/>ratings, complaints flagged"]
    HOME --> OFFER["🎨 Offers & banners ✅<br/>prompt → banner,<br/>owner sets coupon code"]
    HOME --> CAMP["📣 Win-back campaigns ✅<br/>inactive customers →<br/>discount offers"]
    HOME --> PROMPT["🤖 AI prompt box ✅<br/>ask anything in plain words"]
    PROMPT --> Q1["'Recent 5 reservations'"]
    PROMPT --> Q2["'Who has not visited in 45 days?'"]
    PROMPT --> Q3["'Today's sales and top item?' 🔜"]
    PROMPT --> Q4["'Which table is waiting longest?' 🔜"]
```

Roles: **Owner** (everything) · **Manager** (operations, no finance settings) · **Kitchen** (KDS only) · **Cashier** (payments + orders). Staff see only their screen.

---

## 7. Table reservation flow ✅

```mermaid
flowchart TD
    A["Customer on website"] --> B["Pick date · time · guests"]
    B --> C{"Slot capacity<br/>available?"}
    C -->|Full| D["Show nearby free slots"]
    D --> B
    C -->|Available| E["Name + phone → confirm"]
    E --> F["Confirmation code<br/>WhatsApp / SMS reminder 🏭"]
    F --> G["Owner dashboard:<br/>today's reservations"]
    G --> H["Customer arrives → seated<br/>QR ordering takes over"]
    H --> I["No-show marked if absent<br/>after grace time"]
```

---

## 8. AI banner + owner-only coupon flow ✅

```mermaid
flowchart TD
    A["Owner types prompt<br/>'20% off on all coffees this weekend, cozy vibe'"] --> B["System extracts<br/>discount · category · dates"]
    B --> C["Owner enters coupon code<br/>e.g. COFFEE20 + expiry + limits"]
    C --> D{"Code entered<br/>by owner?"}
    D -->|No| E["⛔ Publish blocked<br/>'Coupon code must be created by the owner'"]
    E --> C
    D -->|Yes| F["Banner generated<br/>AI photo + exact text overlay<br/>website · Instagram · WhatsApp sizes"]
    F --> G["Owner preview → approve"]
    G --> H["Published: website offer strip<br/>+ optional Instagram / WhatsApp blast 🏭"]
    H --> I["Customers apply code in QR ordering<br/>eligibility + limits checked"]
    I --> J["Auto-expires after end date<br/>redemptions counted in dashboard"]
```

**Hard rule (built into code): the AI never invents or changes a coupon code. Only the owner creates codes.**

---

## 9. Inactive-customer win-back ✅ (WhatsApp sending 🏭)

```mermaid
flowchart TD
    A["Every visit updates<br/>customer's last-visit date<br/>(QR order · reservation · billing import)"] --> B["Daily automation check"]
    B --> C{"No visit in<br/>30 / 45 / 60 days?"}
    C -->|No| B
    C -->|Yes| D["Customer enters<br/>inactive segment"]
    D --> E["Owner creates campaign<br/>offer + owner-set coupon code"]
    E --> F["Offer sent on WhatsApp / SMS<br/>(consent + opt-out respected)"]
    F --> G{"Customer returns<br/>and uses code?"}
    G -->|Yes| H["Redemption tracked<br/>timer resets, revenue attributed"]
    G -->|No| I["Max 1 offer per month<br/>no spam, then stop"]
```

---

## 10. Feedback + complaint recovery ✅

```mermaid
flowchart TD
    A["Order served / bill paid"] --> B["Feedback link<br/>on status page + WhatsApp 🏭"]
    B --> C["Rating 1–5 + comment"]
    C --> D{"Rating"}
    D -->|4–5 ⭐| E["Thank-you +<br/>'Review us on Google' link"]
    D -->|1–3 ⭐| F["🚨 Owner alerted immediately<br/>complaint flagged in dashboard"]
    F --> G["Owner calls / replies<br/>recovery offer if needed"]
    E --> H["Average rating + trends<br/>in owner dashboard"]
    G --> H
```

---

## 11. Auto-reply chat ✅ (WhatsApp version 🏭)

```mermaid
flowchart TD
    A["Customer asks on website chat / WhatsApp"] --> B{"Question type"}
    B -->|"Timings? Location?<br/>Menu? Offers?"| C["Instant auto-answer<br/>from live cafe data"]
    B -->|"Book a table"| D["Reservation link / flow"]
    B -->|"Complaint / party booking /<br/>anything unusual"| E["Human handoff<br/>owner/staff notified"]
    C --> F["Chat logged in dashboard"]
    D --> F
    E --> F
```

---

## 12. Order status state machine 🔜

```mermaid
stateDiagram-v2
    [*] --> Placed: customer confirms
    Placed --> Accepted: paid online (auto)<br/>or staff accepts (cash)
    Placed --> Cancelled: customer/staff cancels<br/>before acceptance
    Accepted --> Preparing: kitchen starts
    Preparing --> Ready: kitchen done
    Ready --> Served: waiter delivers
    Served --> Closed: bill settled
    Accepted --> Cancelled: only by owner<br/>(refund if paid)
    Closed --> [*]
```

Payment states run in parallel: `Pending → Paid` or `Pending → Failed → retry/counter`, and `Paid → Refunded` (owner only).

---

## 13. Data model (main tables)

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : places
    CUSTOMERS ||--o{ RESERVATIONS : books
    CUSTOMERS ||--o{ FEEDBACK : gives
    TABLES ||--o{ ORDERS : "ordered from"
    ORDERS ||--|{ ORDER_ITEMS : contains
    MENU_ITEMS ||--o{ ORDER_ITEMS : "ordered as"
    ORDERS ||--o| PAYMENTS : "paid via"
    OFFERS ||--o{ REDEMPTIONS : "redeemed in"
    CUSTOMERS ||--o{ REDEMPTIONS : redeems
    CAMPAIGNS ||--o{ CAMPAIGN_MESSAGES : sends
    CUSTOMERS ||--o{ CAMPAIGN_MESSAGES : receives

    CUSTOMERS {
        id PK
        name
        phone UK
        first_visit
        last_visit
        visit_count
        total_spend
        offers_consent
    }
    ORDERS {
        id PK
        customer_id FK
        table_id FK
        status
        payment_status
        subtotal_gst_discount_total
        estimated_ready_at
        placed_at
    }
    PAYMENTS {
        id PK
        order_id FK
        method "upi/card/cash"
        amount
        transaction_id
        marked_by_staff
    }
    OFFERS {
        id PK
        owner_coupon_code UK
        discount
        valid_from_to
        usage_limits
    }
```

---

## 14. Architecture: free demo → production

```mermaid
flowchart LR
    subgraph NOW["Now — free demo ✅"]
        N1["Python + SQLite<br/>one laptop/server"]
        N2["10,000 synthetic customers"]
        N3["Mock WhatsApp log<br/>mock payments 🔜"]
    end
    subgraph PROD["Production — paying cafe 🏭"]
        P1["Cloud server + PostgreSQL<br/>backups, HTTPS, domain"]
        P2["Razorpay live<br/>UPI/cards to cafe account"]
        P3["WhatsApp Business API<br/>templates, consent, opt-out"]
        P4["POS/billing sync<br/>API or daily CSV import"]
        P5["AI APIs<br/>LLM prompt box + image banners"]
    end
    NOW -->|"same code, swap services"| PROD
```

---

## 15. Edge cases designed in

| Situation | Handling |
|---|---|
| Fake order from home | QR has secret table token; cash orders need staff accept |
| Customer double-taps "Order" | Idempotency key — one order only |
| Payment fails after ordering | Order held, retry or pay-at-counter; kitchen not fired until paid/accepted |
| Item runs out mid-day | Owner toggles availability; menu updates instantly |
| Customer wants to add items | Same table bill, new items go to kitchen as round 2 |
| Group wants split bill | Split by item or equal split (phase 2) |
| Kitchen internet drops | KDS keeps last orders; new orders queue and sync; printer KOT as backup |
| Coupon shared to everyone | Private offers check phone eligibility + per-customer limit |
| Customer unhappy | Low rating alerts owner instantly, before it becomes a Google review |

---

## 16. Build order (slowly, phase by phase)

```mermaid
flowchart LR
    P1["Phase 1 🔜<br/>QR menu + ordering<br/>name/phone, cart, coupon<br/>kitchen display, live status<br/>mock payment"] --> P2["Phase 2<br/>Waiting-time engine<br/>table map in dashboard<br/>add-items / rounds"]
    P2 --> P3["Phase 3<br/>Razorpay test mode<br/>cash marking, receipts<br/>sales reports"]
    P3 --> P4["Phase 4<br/>Owner prompt box<br/>order/sales questions<br/>feedback after order"]
    P4 --> P5["Phase 5 🏭<br/>Deploy free + GitHub<br/>WhatsApp API, POS import<br/>pitch Agra cafes"]
```

**Already built (Phase 0 ✅):** website, reservations, feedback, chat, owner dashboard + prompt box, banner generator with owner-only coupon, inactive campaigns, 10,000 seeded customers, 22 tests.

---

## 17. The unique part — why CafeFlow is not "just another QR menu"

QR ordering, KDS and payments are commodity features (Petpooja, DotPe, etc. all have them). CafeFlow's wedge is different:

> **Others sell ordering. CafeFlow brings back regulars and fills empty tables. The QR is just how customer data enters the system.**

### Signature feature 1 — "Mehmaan Memory" (Regulars Engine)
The cafe remembers every customer like a good host does.

```mermaid
flowchart TD
    A["Regular customer scans table QR"] --> B["Phone number recognised"]
    B --> C["'Welcome back, Aarav! Your usual?<br/>Cold coffee, less sugar — one tap reorder'"]
    C --> D["Personal offer if eligible<br/>(owner-created coupon code)"]
    D --> E["Order placed<br/>kitchen note auto-filled: 'less sugar'"]
    E --> F["Staff screen shows:<br/>'⭐ Regular · 14th visit · prefers corner table'"]
    F --> G["Visit updates memory:<br/>usual order, spend, preferences, birthday"]
    G --> H{"Absent 30+ days?"}
    H -->|Yes| I["Win-back message with their usual item:<br/>'Your cold coffee misses you' + owner offer"]
    H -->|No| A
```

Privacy rules: only data from the customer's own orders/details, offers only with consent, one-tap opt-out, never sold/shared.

### Signature feature 2 — Dead-Hours Filler
Cafes lose money 3–6 PM on weekdays. The system predicts empty slots and fills them.

```mermaid
flowchart TD
    A["System learns footfall pattern<br/>from orders + reservations"] --> B["Predicts: 'Tue–Thu 3–6 PM<br/>only 20% tables full'"]
    B --> C["Owner prompt:<br/>'Kal 3-6 baje cafe khaali rehta hai, kuch karo'"]
    C --> D["AI proposes: student study-slot offer<br/>+ banner + target segment<br/>(past student customers)"]
    D --> E["Owner sets coupon code + approves"]
    E --> F["Offer sent to segment only<br/>not a blast to everyone"]
    F --> G["Redemptions + table occupancy<br/>measured in dashboard"]
```

### Signature feature 3 — Group Table Ordering
Everyone at the table scans the same QR, orders from their own phone into one table bill, and splits payment automatically — no single-person cart, no end-of-meal maths.

```mermaid
flowchart TD
    A["4 friends, one table, one QR"] --> B["Each scans, own name + cart"]
    B --> C["One combined kitchen order<br/>items tagged by person"]
    C --> D{"Payment"}
    D -->|Host pays| E["One person pays full bill"]
    D -->|Split| F["Each pays own items<br/>or equal split"]
    E --> G["Everyone becomes a known customer<br/>4 records, not 1"]
    F --> G
```

### Supporting differentiators
- **Hinglish voice/mood ordering:** "300 ke andar kuch spicy, 2 logo ke liye" → AI suggests from live menu (Jain / no-onion / allergen filters).
- **Delay apology automation:** if food crosses promised time, customer gets apology + owner-approved goodwill offer before they get angry; owner alerted.
- **Silent service buttons:** water / clean table / call waiter / bill — from the QR page, into a staff task queue.
- **Tourist mode (Agra):** multilingual menu, spice-level guide, takeaway-for-train timing.
- **Waste/demand forecast:** tomorrow's expected orders → prep list; near-expiry items get owner-approved flash offers instead of dustbin.

---

## 18. Integration blueprint — website + QR as ONE system

Not two products glued together. **One domain, one backend, one database, five faces:**

```mermaid
flowchart TB
    subgraph FACES["Five faces, one system"]
        W["🌐 / — Website<br/>menu · offers · reserve · feedback · chat"]
        Q["📱 /order?table=T5 — QR ordering<br/>cart · coupon · pay · live status"]
        K["👨‍🍳 /kitchen — Kitchen display<br/>accept · preparing · ready"]
        O["🧑‍💼 /owner — Owner dashboard<br/>everything + AI prompt box"]
        C["💵 /counter — Cashier<br/>cash payments · receipts"]
    end
    API["One API server<br/>auth + roles · orders · payments<br/>reservations · offers · campaigns"]
    DB[("One database<br/>customers · menu_items · tables<br/>orders · order_items · payments<br/>reservations · feedback · offers")]
    W --> API
    Q --> API
    K --> API
    O --> API
    C --> API
    API <--> DB
```

### The 6 integration joints (where website and QR actually connect)

1. **One customer identity (phone number).** Reserve on website, order via QR, give feedback, redeem a win-back coupon — all attach to the same customer record. This powers Mehmaan Memory and inactive detection.
2. **One menu.** Owner edits a price/photo/availability once in the dashboard; website menu and QR menu update together. Item sold out → disappears from both instantly.
3. **One offers engine.** Banner published from the owner prompt appears on the website AND on the QR ordering screen; the owner-set coupon code redeems in QR checkout with the same eligibility/limit checks.
4. **Reservation → table session → QR order.** Website booking creates a reservation; when seated, staff opens the table session; QR orders attach to that session and the same customer. Walk-ins skip straight to QR.
5. **One live order stream.** QR order → kitchen display + owner tables map + customer status page all read the same order record. Status changes (Preparing/Ready) reflect everywhere in seconds (polling in demo, WebSockets in production).
6. **One feedback + analytics loop.** After QR order is served/paid, feedback request fires; ratings, sales, top items, waiting times and repeat-vs-new all feed the same owner dashboard and prompt box ("today's sales?", "longest waiting table?").

### Build steps inside the current CafeFlow codebase
1. Add tables: `menu_items`, `cafe_tables` (with QR token), `orders`, `order_items`, `payments`; seed menu + 12 tables.
2. API: `GET /api/menu`, `POST /api/orders` (validates table token, coupon, computes GST/total/wait estimate), `GET /api/orders/:id/status`, kitchen `GET /api/kitchen/orders` + status updates, owner tables/orders views, cashier mark-paid.
3. Pages: `/order` (QR landing + cart + checkout + live status), `/kitchen` (KDS), extend `/owner` with tables map + orders + sales; website menu/offers read from same API.
4. Mock payment first (UPI/cash choice, payment_status), Razorpay test mode later; extend prompt box with order/sales intents; tests for order flow, coupon in checkout, kitchen transitions, wait estimate.

---

## 19. Seasonal theme by owner prompt (Christmas / Diwali / Valentine's...)

Owner does NOT need the developer for festival UI changes, and AI does NOT freely rewrite the site. Middle path: a **theme engine** — pre-designed, brand-safe theme packs that the owner's prompt activates and customises.

```mermaid
flowchart TD
    A["Owner prompt:<br/>'Christmas Eve theme lagao,<br/>25% off hot chocolate, 24-26 Dec'"] --> B["System picks Christmas theme pack<br/>+ extracts offer + dates"]
    B --> C["Owner enters coupon code<br/>(owner-only rule still applies)"]
    C --> D["Preview generated:<br/>deep green + warm red accents,<br/>subtle snowfall, festive hero banner,<br/>'Merry Christmas' greeting,<br/>hot chocolate spotlight, special menu section"]
    D --> E{"Owner approves?"}
    E -->|Edit prompt| A
    E -->|Approve| F["Theme goes live<br/>website + QR ordering screen"]
    F --> G["Auto-reverts to normal theme<br/>after end date (26 Dec midnight)"]
```

Three levels of change:
1. **Prompt-only (owner, instant):** festival themes, colours within brand guardrails, hero banner, greeting copy, special menu section, offer + owner coupon, start/end dates, subtle effects (snowfall, diyas glow, petals). Pre-built theme packs: Christmas, Diwali, New Year, Valentine's, Holi, Monsoon, Independence Day, cafe anniversary.
2. **Prompt + AI generation (owner, preview-approve):** AI banner photo, headline copy variants, colour palette suggestion — always previewed, always within layout/accessibility guardrails, never raw code.
3. **Developer (Saumil):** new layout structure, new features/pages, animations beyond theme effects, integrations. Charged as custom work or included in higher plan.

Why not full AI UI rewriting: one bad prompt could break ordering on the busiest night of the year. Theme packs are tested in advance, so Christmas Eve changes are safe, reversible, and still feel magical. This is also a selling point: "Festival-ready website in 2 minutes, no developer needed."
