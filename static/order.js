/* Broken-photo fallback to embedded local copies (see img-fallbacks.js). */
document.addEventListener("error", (e) => {
  const img = e.target;
  if (!img || img.tagName !== "IMG" || img.dataset.fbk) return;
  const fb = window.CAFE_IMG_FALLBACK || {};
  const src = fb[img.dataset.fallback] || fb.generic;
  if (src && img.src !== src) { img.dataset.fbk = "1"; img.src = src; }
}, true);
/* /order — QR table ordering flow (Phase B3).
   QR entry: /order?table=W2&token=...  ·  No token: demo table picker. */
initThemeToggle();

const params = new URLSearchParams(location.search);
let tableLabel = (params.get("table") || "").toUpperCase();
let tableToken = params.get("token") || "";
let session = null;            // {session_id, table_label, customer, welcome}
let menuItems = [];
let saleFeed = { dish_offers: [], coupons: [] };
let gstRate = 0.05;
const cart = new Map();        // menu_item_id -> {qty, notes}
let couponCode = "";
let couponPreview = null;      // server-priced bill for couponCode + cart
let couponPreviewKey = "";     // cart/code signature couponPreview belongs to
let couponPreviewSeq = 0;      // ignore stale preview responses
let couponChecking = false;
let paymentMethod = "online_mock";
let razorpayEnabled = false;   // B4: true only when server has Razorpay keys
let idempotencyKey = null;     // one per checkout attempt; reset after success
let currentOrder = null;
let statusTimer = null;
let signedInCustomer = null;   // from /api/auth/customer/me, if signed in

/* Welcome coupon hint in the bill: from the order session's customer or the
   signed-in website profile, whichever carries it. */
function showWelcomeHint(customer) {
  const w = customer && customer.welcome_coupon;
  const hint = $("#welcomeCouponHint");
  if (!hint) return;
  if (!w || !w.code || /used|redeem|expired|revoked/i.test(String(w.status || ""))) {
    hint.classList.add("hidden"); hint.innerHTML = "";
    return;
  }
  hint.classList.remove("hidden");
  hint.innerHTML = `Your welcome coupon <strong>${esc(w.code)}</strong> — ${esc(w.percent)}% off${
    w.cap_paise ? ` up to ${rupees(w.cap_paise)}` : ""}. ` +
    `<button type="button" class="link-btn" id="useWelcomeCoupon">Use it</button>`;
  $("#useWelcomeCoupon").addEventListener("click", () => {
    const form = $("#couponForm");
    form.elements.coupon.value = w.code;
    form.requestSubmit();
  });
}

const newKey = () => (crypto.randomUUID ? crypto.randomUUID()
  : "ord-" + Date.now() + "-" + Math.random().toString(16).slice(2));

/* ------------------------------------------------------------ step 1 */
let demoTables = null;

function selectDemoTable(table, { updateUrl = false } = {}) {
  tableLabel = table.label;
  tableToken = table.qr_token;
  document.querySelectorAll(".table-pick").forEach((b) => {
    const selected = b.dataset.label === tableLabel;
    b.classList.toggle("selected", selected);
    b.setAttribute("aria-selected", String(selected));
  });
  $("#sessionTitle").textContent = `Table ${tableLabel} — your details`;
  $("#sessionBtn").disabled = false;
  if (updateUrl && table.qr_path) {
    history.replaceState(null, "", table.qr_path);
  }
}

async function loadDemoPicker(preferredLabel = "") {
  // Demo picker: tokens come from the demo-only endpoint. In production
  // this returns 404 and the caller shows ask-staff copy instead.
  const data = demoTables ? { tables: demoTables }
    : await api("/api/order/demo-tables");
  demoTables = data.tables;
  $("#demoNote").classList.remove("hidden");
  $("#tablePicker").classList.remove("hidden");
  $("#tableGrid").innerHTML = data.tables.map((t) => `
    <button type="button" class="table-pick" data-label="${esc(t.label)}"
            data-token="${esc(t.qr_token)}" role="option" aria-selected="false">
      <strong>${esc(t.label)}</strong>
      <small>${esc(t.zone)} · seats ${t.seats}</small>
    </button>`).join("");
  document.querySelectorAll(".table-pick").forEach((b) => {
    b.addEventListener("click", () => {
      const table = demoTables.find((t) => t.label === b.dataset.label);
      if (table) selectDemoTable(table, { updateUrl: true });
      hideQrRecovery();
      $("#sessionMsg").textContent = "";
    });
  });
  const preferred = data.tables.find(
    (t) => t.label === String(preferredLabel || "").toUpperCase());
  if (preferred) selectDemoTable(preferred, { updateUrl: true });
  return data.tables;
}

function hideQrRecovery() {
  $("#qrRecovery").classList.add("hidden");
  $("#pickDemoTableBtn").classList.add("hidden");
}

function showQrRecovery(error) {
  const data = (error && error.data) || {};
  const recovery = $("#qrRecovery");
  const text = $("#qrRecoveryText");
  const button = $("#pickDemoTableBtn");
  recovery.classList.remove("hidden");
  if (data.demo_mode || data.recovery === "pick_demo_table") {
    text.textContent = data.recovery_message ||
      "This demo link expired after a redeploy. Pick a demo table to load a fresh link.";
    button.classList.remove("hidden");
  } else {
    text.textContent = data.recovery_message ||
      "Please rescan the QR code on your table, or ask staff for help.";
    button.classList.add("hidden");
  }
}

$("#pickDemoTableBtn").addEventListener("click", async () => {
  const button = $("#pickDemoTableBtn");
  const msgEl = $("#sessionMsg");
  button.disabled = true;
  button.textContent = "Loading fresh demo link…";
  try {
    await loadDemoPicker(tableLabel);
    hideQrRecovery();
    msgEl.textContent =
      `Fresh demo link loaded for Table ${tableLabel}. Tap “See the menu” again.`;
    msgEl.className = "form-msg ok";
    $("#tablePicker").scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (e) {
    // Demo endpoint off (production): never expose a picker.
    $("#qrRecoveryText").textContent =
      "Please rescan the QR code on your table, or ask staff for help.";
    button.classList.add("hidden");
  } finally {
    button.disabled = false;
    button.textContent = "Pick a demo table";
  }
});

async function initTable() {
  if (tableLabel && tableToken) {
    $("#sessionTitle").textContent = `Table ${tableLabel} — your details`;
    return;
  }
  try {
    await loadDemoPicker(tableLabel);
  } catch (e) {
    $("#sessionMsg").textContent =
      "Please scan the QR code on your table to order, or ask staff for help.";
    $("#sessionMsg").className = "form-msg err";
    $("#sessionBtn").disabled = true;
  }
}

$("#sessionForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const msgEl = $("#sessionMsg");
  if (!tableLabel || !tableToken) {
    msgEl.textContent = "Pick your table first.";
    msgEl.className = "form-msg err";
    return;
  }
  try {
    session = await post("/api/order/session", {
      table_label: tableLabel, token: tableToken,
      name: f.get("name"), phone: f.get("phone"),
      consent: !!f.get("consent"),
    });
    await loadMenu();
    showMenu();
  } catch (e) {
    msgEl.textContent = e.message;
    msgEl.className = "form-msg err";
    if (e.data && e.data.invalid_table_qr) showQrRecovery(e);
  }
});

/* ------------------------------------------------------------ step 2 */
async function loadMenu() {
  const data = await api("/api/order/menu");
  menuItems = data.items;
  saleFeed = data.sale || { dish_offers: [], coupons: [] };
  gstRate = data.gst_rate || 0.05;
}

function showMenu() {
  $("#stepSession").classList.add("hidden");
  $("#stepStatus").classList.add("hidden");
  $("#stepMenu").classList.remove("hidden");
  $("#pageTitle").innerHTML = `Table ${esc(session.table_label)} — <em>what sounds good?</em>`;
  const c = session.customer;
  $("#welcomeNote").innerHTML = `<strong>${esc(session.welcome)}</strong>` +
    (c.returning ? ` Visit number ${(c.visit_count || 0) + 1} — we kept your corner warm.` : "");
  const usual = menuItems.find((m) => m.name === c.usual_item);
  $("#usualBox").innerHTML = usual ? `
    <div class="bill" style="margin-bottom:1.2rem;display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap">
      <div><strong>Your usual?</strong><br>
      <span class="muted">${esc(usual.name)} · ${rupees(usual.price_paise)}</span></div>
      <button class="btn small" type="button" id="usualBtn">Add my usual</button>
    </div>` : "";
  const ub = $("#usualBtn");
  if (ub) ub.addEventListener("click", () => { setQty(usual.id, qtyOf(usual.id) + 1); });

  const cats = [...new Set(menuItems.map((m) => m.category))];
  $("#catTabs").innerHTML = ["All", ...cats].map((cat, i) =>
    `<button type="button" role="tab" data-cat="${esc(cat)}" class="${i === 0 ? "active" : ""}">${esc(cat)}</button>`).join("");
  document.querySelectorAll("#catTabs button").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll("#catTabs button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      renderMenu(b.dataset.cat);
    });
  });
  renderOnOfferRail();
  renderMenu("All");
  showWelcomeHint(c.welcome_coupon ? c : signedInCustomer);
  renderBill();
}

const qtyOf = (id) => (cart.get(id) || {}).qty || 0;

function setQty(id, qty) {
  const entry = cart.get(id) || { qty: 0, notes: "" };
  entry.qty = Math.max(0, Math.min(20, qty));
  if (entry.qty === 0) cart.delete(id); else cart.set(id, entry);
  document.querySelectorAll(`[data-qty-for="${id}"]`).forEach((el) => {
    el.textContent = entry.qty;
  });
  renderBill();
  if (couponCode) refreshCouponPreview();
}

/* On offer today rail: owner dish offers + live coupons pinned above
   the categories so nobody has to scroll the menu to find the sale. */
function renderOnOfferRail() {
  const rail = $("#onOfferRail");
  if (!rail) return;
  const dish = saleFeed.dish_offers || [];
  const coupons = saleFeed.coupons || [];
  rail.classList.toggle("hidden", !dish.length && !coupons.length);
  if (!dish.length && !coupons.length) { rail.innerHTML = ""; return; }
  rail.innerHTML = `
    <div class="on-offer-head"><h3>On offer today</h3>
    <p class="muted">Price cuts already applied · coupons at the bill.</p></div>
    <div class="sale-rail">
    ${dish.map((d) => `<article class="sale-card" role="listitem">
      <img src="${esc(d.img || "")}" alt="${esc(d.name)}" loading="lazy" decoding="async">
      <div class="sale-card-body">
        <p class="sale-kicker">Dish offer</p>
        <h3>${esc(d.name)}</h3>
        <p class="sale-price"><span class="price-strike">${rupees(d.original_price_paise)}</span><strong>${rupees(d.price_paise)}</strong>
          <span class="sale-save">save ${rupees(d.save_paise)} (${d.save_percent}%)</span></p>
        <div class="qty-ctrl">
          <button type="button" data-dec="${d.menu_item_id}" aria-label="Remove one ${esc(d.name)}">−</button>
          <span class="qty" data-qty-for="${d.menu_item_id}">${qtyOf(d.menu_item_id)}</span>
          <button type="button" data-inc="${d.menu_item_id}" aria-label="Add one ${esc(d.name)}">+</button>
        </div>
      </div></article>`).join("")}
    ${coupons.map((o) => `<article class="sale-card coupon" role="listitem">
      <div class="sale-card-body">
        <p class="sale-kicker">Coupon</p>
        <h3>${esc(o.terms || o.title)}</h3>
        <p class="sale-terms">${o.min_order_paise ? `Min order ${rupees(o.min_order_paise)} · ` : ""}one coupon per order</p>
        <div class="offer-code"><span class="code">${esc(o.coupon_code)}</span>
        <button type="button" class="copy-btn dark" data-use-coupon="${esc(o.coupon_code)}">Use at bill</button></div>
      </div></article>`).join("")}
    </div>`;
  rail.querySelectorAll("[data-inc]").forEach((b) =>
    b.addEventListener("click", () => {
      const id = +b.dataset.inc; setQty(id, qtyOf(id) + 1); toggleNote(id);
    }));
  rail.querySelectorAll("[data-dec]").forEach((b) =>
    b.addEventListener("click", () => {
      const id = +b.dataset.dec; setQty(id, qtyOf(id) - 1); toggleNote(id);
    }));
  rail.querySelectorAll("[data-use-coupon]").forEach((b) =>
    b.addEventListener("click", () => {
      const form = $("#couponForm");
      form.elements.coupon.value = b.dataset.useCoupon;
      form.requestSubmit();
      $("#checkout").scrollIntoView({ behavior: "smooth" });
    }));
}
function updateOfferHint(lines, subtotal) {
  const hint = $("#offerHint");
  if (!hint) return;
  let text = "";
  const offers = saleFeed.coupons || [];
  if (subtotal > 0 && offers.length) {
    const scored = offers.map((o) => {
      const type = o.eligible_type || "all";
      const elig = lines.reduce((s, l) => {
        const ok = type === "all"
          || (type === "items" && (o.eligible_item_ids || []).includes(l.item.id))
          || (type === "categories" && (o.eligible_categories || [])
              .some((c) => c.toLowerCase() === String(l.item.category || "").toLowerCase()));
        return ok ? s + l.item.price_paise * l.qty : s;
      }, 0);
      return { o, elig };
    }).filter((x) => x.elig > 0)
      .sort((a, b) => (a.o.min_order_paise || 0) - (b.o.min_order_paise || 0));
    const ready = scored.find((x) => subtotal >= (x.o.min_order_paise || 0));
    if (ready && couponCode !== ready.o.coupon_code) {
      text = `Your order qualifies for ${ready.o.coupon_code} — ${ready.o.terms || ready.o.title}. Apply it above (one coupon per order).`;
    } else if (!ready && scored.length) {
      const more = (scored[0].o.min_order_paise || 0) - subtotal;
      if (more > 0) text = `Add ${rupees(more)} more to use ${scored[0].o.coupon_code} (${scored[0].o.terms || scored[0].o.title}).`;
    }
  }
  hint.textContent = text;
  hint.classList.toggle("hidden", !text);
}
function renderMenu(cat) {
  const items = menuItems.filter((m) => cat === "All" || m.category === cat)
    .sort((a, b) => (b.highlighted ? 1 : 0) - (a.highlighted ? 1 : 0));
  $("#menuList").innerHTML = items.map((m) => `
    <article class="order-item">
      <img src="${esc(m.img)}" alt="${esc(m.name)}" loading="lazy">
      <div>
        <h3>${m.veg ? '<span class="veg-dot" title="Vegetarian"></span>' : ""}${esc(m.name)}${m.offer_price_paise ? `<span class="offer-badge">On offer</span>` : ""}${m.highlighted ? `<span class="highlight-badge">${esc(m.highlight_badge || "Highlighted")}</span>` : ""}</h3>
        <p class="desc">${esc(m.description || "")}</p>
        <p class="meta">${esc(m.category)} · about ${m.prep_time_min} min${m.tag ? " · " + esc(m.tag) : ""}</p>
        <input class="note-input ${qtyOf(m.id) ? "" : "hidden"}" data-note-for="${m.id}"
               placeholder="Note for the kitchen — less sugar, extra hot…"
               value="${esc((cart.get(m.id) || {}).notes || "")}" maxlength="200">
      </div>
      <div class="item-side">
        <p class="price">${m.offer_price_paise ? `<span class="price-strike">${rupees(m.original_price_paise)}</span>` : ""}${rupees(m.price_paise)}</p>
        <div class="qty-ctrl">
          <button type="button" data-dec="${m.id}" aria-label="Remove one ${esc(m.name)}">−</button>
          <span class="qty" data-qty-for="${m.id}">${qtyOf(m.id)}</span>
          <button type="button" data-inc="${m.id}" aria-label="Add one ${esc(m.name)}">+</button>
        </div>
      </div>
    </article>`).join("");
  document.querySelectorAll("[data-inc]").forEach((b) =>
    b.addEventListener("click", () => {
      const id = +b.dataset.inc; setQty(id, qtyOf(id) + 1); toggleNote(id);
    }));
  document.querySelectorAll("[data-dec]").forEach((b) =>
    b.addEventListener("click", () => {
      const id = +b.dataset.dec; setQty(id, qtyOf(id) - 1); toggleNote(id);
    }));
  document.querySelectorAll("[data-note-for]").forEach((inp) =>
    inp.addEventListener("input", () => {
      const entry = cart.get(+inp.dataset.noteFor);
      if (entry) entry.notes = inp.value;
    }));
}
function toggleNote(id) {
  const inp = document.querySelector(`[data-note-for="${id}"]`);
  if (inp) inp.classList.toggle("hidden", qtyOf(id) === 0);
}

function cartLines() {
  return [...cart.entries()].map(([id, e]) => ({
    item: menuItems.find((m) => m.id === id), qty: e.qty, notes: e.notes,
  })).filter((l) => l.item && l.qty > 0);
}

function couponCartKey(code = couponCode) {
  return code + "|" + cartLines()
    .map((l) => `${l.item.id}:${l.qty}`).sort().join(",");
}

function syncCouponButtons() {
  const input = $("#couponForm")?.elements.coupon;
  const applyBtn = $("#couponApplyBtn");
  const removeBtn = $("#couponRemoveBtn");
  if (!input || !applyBtn || !removeBtn) return;
  const entered = input.value.trim().toUpperCase();
  const applied = !!couponCode && entered === couponCode && !!couponPreview
    && couponPreviewKey === couponCartKey();
  applyBtn.textContent = couponChecking ? "Checking…"
    : applied ? "Applied ✓" : "Apply";
  applyBtn.classList.toggle("applied", applied);
  applyBtn.disabled = couponChecking;
  removeBtn.classList.toggle("hidden", !couponCode);
  removeBtn.disabled = couponChecking;
  const placeBtn = $("#placeOrderBtn");
  if (placeBtn) placeBtn.disabled = couponChecking;
}

async function refreshCouponPreview() {
  if (!couponCode || !session) return null;
  const lines = cartLines();
  const key = couponCartKey();
  if (!lines.length) {
    couponCode = ""; couponPreview = null; couponPreviewKey = "";
    const m = $("#couponMsg");
    m.textContent = "Coupon removed — add an item, then apply it again.";
    m.className = "form-msg err";
    $("#couponForm").elements.coupon.value = "";
    renderBill();
    return null;
  }
  const seq = ++couponPreviewSeq;
  couponChecking = true;
  syncCouponButtons();
  renderBill();
  try {
    const preview = await post("/api/order/coupon-preview", {
      session_id: session.session_id,
      items: lines.map((l) => ({ menu_item_id: l.item.id, qty: l.qty, notes: l.notes })),
      coupon_code: couponCode,
    });
    if (seq !== couponPreviewSeq) return null; // cart/code changed meanwhile
    couponPreview = preview;
    couponPreviewKey = key;
    const m = $("#couponMsg");
    m.textContent = `Coupon ${couponCode} applied — you save ${rupees(preview.discount_paise)}.`;
    m.className = "form-msg ok";
    return preview;
  } catch (e) {
    if (seq !== couponPreviewSeq) return null;
    const failed = couponCode;
    couponCode = ""; couponPreview = null; couponPreviewKey = "";
    const m = $("#couponMsg");
    m.textContent = e.message;
    m.className = "form-msg err";
    /* Keep the typed code visible for correction, but it is NOT applied. */
    $("#couponForm").elements.coupon.value = failed;
    return null;
  } finally {
    if (seq === couponPreviewSeq) {
      couponChecking = false;
      renderBill();
    }
  }
}

function renderBill(serverOrder) {
  const lines = cartLines();
  const subtotal = lines.reduce((s, l) => s + l.item.price_paise * l.qty, 0);
  updateOfferHint(lines, subtotal);
  const previewCurrent = couponCode && couponPreview
    && couponPreviewKey === couponCartKey();
  const discount = previewCurrent ? couponPreview.discount_paise : 0;
  const gst = previewCurrent ? couponPreview.gst_paise
    : Math.round(subtotal * gstRate);
  const total = previewCurrent ? couponPreview.total_paise : subtotal + gst;
  $("#billLines").innerHTML = lines.length ? `
    ${lines.map((l) => `<div class="bill-row"><span>${l.qty} × ${esc(l.item.name)}</span>
      <span>${rupees(l.item.price_paise * l.qty)}</span></div>`).join("")}
    <div class="bill-row"><span class="muted">Subtotal</span><span>${rupees(subtotal)}</span></div>
    ${couponCode && previewCurrent ? `<div class="bill-row"><span>Coupon ${esc(couponCode)}</span>
      <span>−${rupees(discount)}</span></div>` : ""}
    ${couponCode && !previewCurrent ? `<div class="bill-row"><span>Coupon ${esc(couponCode)}</span>
      <span class="muted">Checking…</span></div>` : ""}
    <div class="bill-row"><span class="muted">GST (${Math.round(gstRate * 100)}%)</span><span>${rupees(gst)}</span></div>
    <div class="bill-row total"><span>To pay</span><span>${rupees(total)}</span></div>`
    : '<p class="muted">Add something from the menu first.</p>';
  const count = lines.reduce((s, l) => s + l.qty, 0);
  $("#cartBar").classList.toggle("hidden", count === 0 || !$("#stepMenu").offsetParent);
  $("#cartCount").textContent = count ? `${count} item${count > 1 ? "s" : ""}` : "";
  $("#cartTotal").textContent = count ? "· " + rupees(total) : "";
  syncCouponButtons();
}

$("#couponForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const code = new FormData(ev.target).get("coupon").trim().toUpperCase();
  const m = $("#couponMsg");
  if (!code) {
    couponPreviewSeq++;
    couponChecking = false;
    const hadCoupon = !!couponCode;
    m.textContent = hadCoupon ? "Coupon removed." : "Enter a coupon code first.";
    couponCode = ""; couponPreview = null; couponPreviewKey = "";
    m.className = hadCoupon ? "form-msg ok" : "form-msg err";
    ev.target.elements.coupon.value = "";
    renderBill();
    return;
  }
  if (!cartLines().length) {
    m.textContent = "Add an item first, then apply the coupon.";
    m.className = "form-msg err";
    return;
  }
  const replaced = couponCode && couponCode !== code ? couponCode : "";
  couponCode = code;
  couponPreview = null; couponPreviewKey = "";
  ev.target.elements.coupon.value = couponCode;
  const preview = await refreshCouponPreview();
  if (preview && replaced) {
    m.textContent = `Only one coupon per order — ${code} replaced ${replaced}. You save ${rupees(preview.discount_paise)}.`;
    m.className = "form-msg ok";
  }
});
$("#couponForm").elements.coupon.addEventListener("input", syncCouponButtons);
$("#couponRemoveBtn").addEventListener("click", () => {
  couponPreviewSeq++;
  couponChecking = false;
  couponCode = ""; couponPreview = null; couponPreviewKey = "";
  $("#couponForm").elements.coupon.value = "";
  const m = $("#couponMsg");
  m.textContent = "Coupon removed.";
  m.className = "form-msg ok";
  renderBill();
});

document.querySelectorAll(".pay-choice").forEach((b) => {
  b.addEventListener("click", () => {
    document.querySelectorAll(".pay-choice").forEach((x) => {
      x.classList.remove("selected"); x.setAttribute("aria-checked", "false");
    });
    b.classList.add("selected"); b.setAttribute("aria-checked", "true");
    paymentMethod = b.dataset.pay;
  });
});

$("#placeOrderBtn").addEventListener("click", async () => {
  const msgEl = $("#orderMsg");
  const lines = cartLines();
  if (!lines.length) {
    msgEl.textContent = "Add at least one item first.";
    msgEl.className = "form-msg err";
    return;
  }
  if (!idempotencyKey) idempotencyKey = newKey();
  const btn = $("#placeOrderBtn");
  btn.disabled = true; btn.textContent = "Placing order…";
  try {
    currentOrder = await post("/api/order/orders", {
      session_id: session.session_id,
      items: lines.map((l) => ({ menu_item_id: l.item.id, qty: l.qty, notes: l.notes })),
      payment_method: paymentMethod,
      idempotency_key: idempotencyKey,
      coupon_code: couponCode || undefined,
    });
    idempotencyKey = null;
    cart.clear(); couponCode = ""; couponPreview = null; couponPreviewKey = "";
    $("#couponForm").elements.coupon.value = "";
    $("#couponMsg").textContent = "";
    if (currentOrder.checkout) {
      await openRazorpayCheckout(currentOrder.checkout);
    }
    showStatus();
  } catch (e) {
    msgEl.textContent = e.message;
    msgEl.className = "form-msg err";
  } finally {
    btn.disabled = false; btn.textContent = "Place order";
  }
});

/* ------------------------------------------------------------ step 3 */
const STEPS = ["placed", "accepted", "preparing", "ready", "served"];
const STEP_LABEL = { placed: "Placed", accepted: "Accepted", preparing: "Preparing",
                     ready: "Ready", served: "Served" };

function showStatus() {
  $("#stepMenu").classList.add("hidden");
  $("#cartBar").classList.add("hidden");
  $("#stepStatus").classList.remove("hidden");
  $("#pageTitle").innerHTML = `Table ${esc(session.table_label)} — <em>order #${currentOrder.id}</em>`;
  renderStatus(currentOrder);
  clearInterval(statusTimer);
  statusTimer = setInterval(pollStatus, 4000);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function pollStatus() {
  try {
    currentOrder = await api(
      `/api/order/orders/${currentOrder.id}/status?session_id=${session.session_id}`);
    renderStatus(currentOrder);
    if (["served", "closed", "cancelled"].includes(currentOrder.status)) {
      clearInterval(statusTimer);
    }
  } catch (e) { /* keep polling; transient network */ }
}

function renderStatus(o) {
  const idx = STEPS.indexOf(o.status);
  $("#statusSteps").innerHTML = STEPS.map((s, i) => `
    <div class="status-step ${i < idx ? "done" : i === idx ? "now" : ""}">${STEP_LABEL[s]}</div>`).join("");
  const wait = o.wait_range_minutes || [o.estimated_minutes, o.estimated_minutes];
  if (o.status === "cancelled") {
    $("#waitBig").textContent = "Order cancelled";
    $("#statusText").textContent = o.payment_status === "paid"
      ? "Food payment is non-refundable, so this payment is not refunded. Please ask staff if this was a mistake."
      : "Please ask staff if this was a mistake.";
  } else if (o.status === "ready") {
    $("#waitBig").textContent = "Ready — coming to your table";
    $("#statusText").textContent = "Fresh off the counter.";
  } else if (["served", "closed"].includes(o.status)) {
    $("#waitBig").textContent = "Served. Enjoy.";
    $("#statusText").textContent = "Add more items anytime, or ask for the bill below.";
  } else if (o.status === "placed") {
    $("#waitBig").textContent = `About ${wait[0]}–${wait[1]} min`;
    $("#statusText").textContent =
      "Waiting for staff to accept (pay-at-counter orders). Please pay at the counter when you leave.";
  } else {
    $("#waitBig").textContent = `About ${wait[0]}–${wait[1]} min`;
    $("#statusText").textContent = o.status === "preparing"
      ? "The kitchen is on it." : "Accepted — the kitchen queue is moving.";
  }
  $("#statusEyebrow").textContent =
    `Order #${o.id} · ${o.payment_status === "paid" ? "Paid" : "Pay at counter"}`;
  $("#statusBill").innerHTML = `
    ${o.items.map((i) => `<div class="bill-row"><span>${i.qty} × ${esc(i.name)}${i.notes ? ` <span class="muted">(${esc(i.notes)})</span>` : ""}${i.list_price_paise && i.list_price_paise > i.price_paise ? ` <span class="muted">(dish offer, was ${rupees(i.list_price_paise)})</span>` : ""}</span>
      <span>${rupees(i.price_paise * i.qty)}${i.discount_paise ? `<br><small class="muted">coupon −${rupees(i.discount_paise)}</small>` : ""}</span></div>`).join("")}
    <div class="bill-row"><span class="muted">Subtotal</span><span>${rupees(o.subtotal_paise)}</span></div>
    ${o.discount_paise ? `<div class="bill-row"><span class="muted">Coupon ${esc(o.coupon_code || (o.coupon_codes || [])[0] || "")}</span><span>−${rupees(o.discount_paise)}</span></div>` : ""}
    <div class="bill-row"><span class="muted">GST</span><span>${rupees(o.gst_paise)}</span></div>
    ${o.booking_token_adjustment_paise ? `<div class="bill-row"><span>Table-only booking token adjusted</span><span>−${rupees(o.booking_token_adjustment_paise)}</span></div>` : ""}
    <div class="bill-row total"><span>Total</span><span>${rupees(o.total_paise)}</span></div>
    ${o.token_excess_paise ? `<div class="bill-row"><span>Booking token excess — cafe credit</span><span>${rupees(o.token_excess_paise)}</span></div>
    <p class="muted small">Your table-only booking token covered more than this bill. The excess stays as cafe credit — ask at the counter.</p>` : ""}`;
}

document.querySelectorAll("[data-service]").forEach((b) => {
  b.addEventListener("click", async () => {
    const m = $("#serviceMsg");
    try {
      await post("/api/order/service-request",
        { session_id: session.session_id, kind: b.dataset.service });
      b.classList.add("sent");
      b.textContent = b.textContent.replace(/ ✓$/, "") + " ✓";
      m.textContent = "Sent — staff can see it on their screen.";
      m.className = "form-msg ok";
    } catch (e) {
      m.textContent = e.message;
      m.className = "form-msg err";
    }
  });
});

$("#addMoreBtn").addEventListener("click", () => {
  clearInterval(statusTimer);
  showMenu();
});

initTable();

/* Signed in on the website? Prefill name/phone (guest ordering still fine). */
(async () => {
  try {
    const { customer } = await api("/api/auth/customer/me");
    signedInCustomer = customer;
    showWelcomeHint(customer);
    const form = $("#sessionForm");
    form.elements.name.value = customer.name;
    form.elements.phone.value = customer.phone;
    $("#sessionHint").textContent =
      `Signed in as ${customer.name} — just pick your table and order.`;
  } catch { /* guest at the table: name + phone as usual */ }
})();

/* B4 Razorpay: checkout.js loaded only when server reports keys configured.
   Signature is verified server-side; webhook is the backstop. */
function loadCheckoutScript() {
  return new Promise((resolve, reject) => {
    if (window.Razorpay) return resolve();
    const sc = document.createElement("script");
    sc.src = "https://checkout.razorpay.com/v1/checkout.js";
    sc.onload = resolve; sc.onerror = reject;
    document.head.appendChild(sc);
  });
}
async function openRazorpayCheckout(checkout) {
  await loadCheckoutScript();
  return new Promise((resolve) => {
    const rzp = new Razorpay({
      key: checkout.key_id,
      amount: checkout.amount_paise,
      currency: checkout.currency,
      order_id: checkout.razorpay_order_id,
      name: checkout.name,
      description: checkout.description,
      handler: async (resp) => {
        try {
          await post("/api/order/payments/razorpay/verify", {
            order_id: checkout.order_id,
            session_id: session.session_id,
            razorpay_order_id: resp.razorpay_order_id,
            razorpay_payment_id: resp.razorpay_payment_id,
            razorpay_signature: resp.razorpay_signature,
          });
        } catch (e) { /* webhook will reconcile; status polling shows truth */ }
        resolve();
      },
      modal: { ondismiss: resolve },
    });
    rzp.open();
  });
}
(async () => {
  try {
    const cfg = await api("/api/order/payment-config");
    razorpayEnabled = !!cfg.razorpay_enabled;
    const onlineBtn = document.querySelector('[data-pay="online_mock"]');
    if (onlineBtn && razorpayEnabled) {
      onlineBtn.dataset.pay = "razorpay";
      onlineBtn.querySelector("small").textContent =
        "UPI / card via Razorpay. Order fires to the kitchen after payment.";
      paymentMethod = "razorpay";
    } else if (onlineBtn && cfg.mock_online_label) {
      onlineBtn.querySelector("small").textContent =
        cfg.mock_online_label + " Order fires straight to the kitchen.";
    }
  } catch { /* mock label in HTML already honest */ }
})();

/* AI-designed live banner on the QR ordering screen too. */
(async () => {
  try {
    const res = await fetch("/api/banner");
    const { banner } = await res.json();
    const box = document.querySelector("#liveBanner");
    if (!banner || !box) return;
    box.innerHTML = `<img class="banner-svg" alt="${esc(banner.headline)}" src="${esc(banner.svg_url)}" loading="lazy">`;
    box.classList.remove("hidden");
  } catch { /* no live banner */ }
})();
