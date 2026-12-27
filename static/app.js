const $ = (s) => document.querySelector(s);
const api = async (path, opts = {}) => {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 6000);
  let r;
  try {
    r = await fetch(path, { headers: { "Content-Type": "application/json" },
                            signal: ctrl.signal, ...opts });
  } catch (e) {
    throw new Error(e.name === "AbortError"
      ? "This is taking longer than usual — the cafe server may be waking up. Please retry."
      : "Could not reach the cafe. Check your connection and retry.");
  } finally { clearTimeout(timer); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
};
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
/* Image fallbacks: if the Pexels CDN is unreachable, swap any broken photo
   to the embedded local copy (static/img-fallbacks.js). Capture phase catches
   dynamically inserted imgs too; the scan catches ones that failed before
   this script ran. data-fallback picks hero/signature, default generic. */
function fixBrokenImg(img) {
  if (!img || img.tagName !== "IMG" || img.dataset.fbk) return;
  const fb = window.CAFE_IMG_FALLBACK || {};
  const src = fb[img.dataset.fallback] || fb.generic;
  if (!src || img.src === src) return;
  img.dataset.fbk = "1"; img.src = src;
}
document.addEventListener("error", (e) => fixBrokenImg(e.target), true);
document.querySelectorAll("img").forEach((img) => {
  if (img.complete && img.naturalWidth === 0 && img.getAttribute("src")) fixBrokenImg(img);
});
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const humanDate = (iso) => {
  const d = new Date(iso + "T12:00:00+05:30");
  return isNaN(d) ? iso : d.toLocaleDateString("en-IN",
    { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
};
const humanDateFull = (iso) => {
  const d = new Date(iso + "T12:00:00+05:30");
  return isNaN(d) ? iso : d.toLocaleDateString("en-IN",
    { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
};
function dateLabel(iso) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const tmr = new Date(today + "T12:00:00+05:30"); tmr.setDate(tmr.getDate() + 1);
  const tmrStr = tmr.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (iso === today) return "Today, " + humanDate(iso);
  if (iso === tmrStr) return "Tomorrow, " + humanDate(iso);
  return humanDateFull(iso);
}
function updateAvailabilityHead(date) {
  const head = $("#availabilityHead"); if (!head) return;
  const d = date || window._availDate ||
    document.querySelector('#reserveForm input[name="date"]')?.value;
  head.textContent = "Times for " + selectedTable.id + (d ? " · " + dateLabel(d) : "");
}
function msg(el, text, ok) { el.textContent = text; el.className = "form-msg " + (ok ? "ok" : "err"); }
function table(rows) {
  if (!rows || !rows.length) return "<p class='muted'>No rows.</p>";
  const cols = Object.keys(rows[0]);
  return `<table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>` +
    `<tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".nav-toggle, .chat-toggle, .floor-zoom button");
  if (b && e.detail > 0) b.blur();
});
function toast(text) {
  const t = $("#toast"); t.textContent = text; t.classList.remove("hidden");
  clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.add("hidden"), 2600);
}

/* Photos: Pexels CDN is the PRIMARY source everywhere (local copies are not
   deployed). Every URL below was verified HTTP 200. Credits: static/img/CREDITS.md */
const PX = (id, w = 1200) => `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=${w}`;
const PHOTOS = {
  "hero-interior.jpg": PX(12389014, 1600), "iced-latte.jpg": PX(9454726),
  "croissant.jpg": PX(35135152), "friends.jpg": PX(12191303),
  "friends2.jpg": PX(4920888), "cappuccino.jpg": PX(2112749),
  "chai.jpg": PX(5947062), "sandwich.jpg": PX(31402793),
  "pasta.jpg": "https://images.pexels.com/photos/19098019/pexels-photo-19098019.png?auto=compress&cs=tinysrgb&w=1200",
  "barista.jpg": PX(312420), "matcha.jpg": PX(32713603),
  "brownie.jpg": PX(9778158), "study.jpg": PX(4442096),
};
const photoFor = (src) => PHOTOS[String(src || "").split("/").pop()] || src;

/* ------------------------------------------------------------ floor plan */
const TABLES = [
  { id: "W1", name: "Window table W1", zone: "Window row", x: 175, y: 150, r: 34, chairs: 2, capacity: "2 guests",
    vibe: "Golden-hour matcha for two. The glass, the road, the light doing all the work.",
    best: "5 – 7 PM", order: "Dirty Matcha + Strawberry Matcha", snap: true,
    img: PX(8472178), alt: "Two matcha lattes on a light wood table by the window" },
  { id: "W2", name: "Window table W2", zone: "Window row", x: 330, y: 150, r: 34, chairs: 2, capacity: "2 guests",
    vibe: "The famous one. Morning sun throws leaf shadows across the wood — our most photographed seat.",
    best: "10 AM – 12 PM", order: "Taj Spanish Iced Latte + Butter Croissant", snap: true,
    img: PX(26558166), alt: "Latte art cup in dappled sunlight and shadow on a wooden table" },
  { id: "W3", name: "Window table W3", zone: "Window row", x: 485, y: 150, r: 34, chairs: 2, capacity: "2 guests",
    vibe: "Quieter end of the glass. A book, a chai, and Fatehabad Road going about its day.",
    best: "11 AM – 2 PM", order: "Masala Chai + Butter Croissant",
    img: PX(2983022), alt: "Bright plant-filled cafe interior with wooden tables by the windows" },
  { id: "C1", name: "Corner table C1", zone: "Plant corner", x: 178, y: 282, r: 38, chairs: 2, capacity: "2 guests",
    vibe: "Wrapped in green. Soft light all day, the matcha photographs itself here.",
    best: "All day", order: "Strawberry Matcha", snap: true,
    img: PX(14430999), alt: "Matcha latte with latte art in a ceramic cup in soft light" },
  { id: "C2", name: "Corner table C2", zone: "Lamp corner", x: 575, y: 320, r: 38, chairs: 2, capacity: "2 guests",
    vibe: "Under the pendant lamps. After seven this is the date table — low voices, warm light, dessert.",
    best: "7 – 11 PM", order: "Basque Cheesecake + Taj Spanish Iced Latte", snap: true,
    img: PX(776538), alt: "Pendant lamps glowing warmly over the cafe in the evening" },
  { id: "S1", name: "Study seat S1", zone: "Study counter", x: 118, y: 232, r: 24, chairs: 1, capacity: "1 guest",
    vibe: "Plug point, patient Wi-Fi, nobody hovering. Your chapter-four seat.",
    best: "11 AM – 5 PM", order: "Vietnamese Cold Brew",
    img: PX(3766227), alt: "Student working on a laptop by a cafe window with coffee" },
  { id: "S2", name: "Study seat S2", zone: "Study counter", x: 118, y: 322, r: 24, chairs: 1, capacity: "1 guest",
    vibe: "Middle of the counter, espresso machine soundtrack at a respectful distance.",
    best: "11 AM – 5 PM", order: "Cappuccino, then a croissant at hour two",
    img: PX(1851464), alt: "Woman working on a laptop at a cafe table with coffee" },
  { id: "S3", name: "Study seat S3", zone: "Study counter", x: 118, y: 412, r: 24, chairs: 1, capacity: "1 guest",
    vibe: "End seat, wall on one side, plants on the other. Deep-work approved.",
    best: "11 AM – 5 PM", order: "Masala Chai + Grilled Sandwich",
    img: PX(6612807), alt: "Calm laptop work session in a cafe corner" },
  { id: "G1", name: "Group table G1", zone: "The big round table", x: 360, y: 385, r: 62, chairs: 6, capacity: "4–6 guests",
    vibe: "The loud-in-a-good-way table. Shared plates, order in rounds, flat-lay from above at noon.",
    best: "12 – 3 PM, weekends", order: "Shared bakes + matcha + cold brew tonic", snap: true,
    img: PX(4920853), alt: "Friends laughing together around a cafe table with coffee" },
  { id: "B1", name: "Bar seat B1", zone: "Espresso bar", x: 628, y: 205, r: 23, chairs: 1, capacity: "1 guest",
    vibe: "Front row to the pour. Watch your latte art happen, then photograph it close.",
    best: "10 AM – 12 PM", order: "Cappuccino in ceramic", snap: true,
    img: PX(15747026), alt: "Leaf latte art close-up in a ceramic cup at the bar" },
  { id: "B2", name: "Bar seat B2", zone: "Espresso bar", x: 628, y: 290, r: 23, chairs: 1, capacity: "1 guest",
    vibe: "Ten-minute caffeine, done properly. In, poured, out — or stay for the aroma.",
    best: "Anytime", order: "Cold Brew Tonic",
    img: PX(302897), alt: "Barista pouring steamed milk from a steel pitcher" },
  { id: "B3", name: "Bar seat B3", zone: "Espresso bar", x: 628, y: 375, r: 23, chairs: 1, capacity: "1 guest",
    vibe: "Next to the bakes case. Dangerous seat. The cheesecake is right there.",
    best: "4 – 7 PM", order: "Basque Cheesecake + Masala Chai",
    img: PX(2478351), alt: "Flat lay of latte art and a slice of cake on a cafe table" },
];
let selectedTable = TABLES.find((t) => t.id === "W2");
let busyTables = new Set();

function chairPositions(t) {
  const out = [];
  for (let i = 0; i < t.chairs; i++) {
    const a = (i / t.chairs) * Math.PI * 2 - Math.PI / 2;
    out.push([t.x + Math.cos(a) * (t.r + 17), t.y + Math.sin(a) * (t.r + 17)]);
  }
  return out;
}
function renderFloorPlan() {
  $("#planTables").innerHTML = TABLES.map((t) => `
    <g class="plan-table ${busyTables.has(t.id) ? "busy" : ""} ${selectedTable.id === t.id ? "selected" : ""}"
       data-table="${t.id}" tabindex="0" role="button"
       aria-pressed="${selectedTable.id === t.id}" aria-label="${esc(t.name)}, ${esc(t.capacity)}${busyTables.has(t.id) ? ", likely taken today" : ""}${t.snap ? ", photo spot" : ""}">
      ${chairPositions(t).map(([cx, cy]) => `<circle class="chair" cx="${cx.toFixed(0)}" cy="${cy.toFixed(0)}" r="11"/>`).join("")}
      <circle class="top" cx="${t.x}" cy="${t.y}" r="${t.r}"/>
      <text x="${t.x}" y="${t.y + 5}">${t.id}</text>
      ${t.snap ? `<circle class="snap-dot" cx="${t.x + t.r * 0.78}" cy="${t.y - t.r * 0.78}" r="6"/>` : ""}
    </g>`).join("");
  const chips = $("#tableChips");
  if (chips) {
    chips.innerHTML = TABLES.map((t) =>
      `<button type="button" data-chip="${t.id}" aria-pressed="${selectedTable.id === t.id}"
        aria-label="Choose ${esc(t.name)}">${t.id}</button>`).join("");
    chips.querySelectorAll("[data-chip]").forEach((b) =>
      b.addEventListener("click", () => selectTable(b.dataset.chip, false)));
  }
  document.querySelectorAll("[data-table]").forEach((g) => {
    const pick = () => selectTable(g.dataset.table, false);
    g.addEventListener("click", pick);
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
  });
}
function selectTable(id, scrollToReserve) {
  const t = TABLES.find((x) => x.id === id); if (!t) return;
  selectedTable = t;
  renderFloorPlan();
  const busy = busyTables.has(t.id);
  $("#tableDetail").innerHTML = `
    <figure><img src="${t.img}" alt="${esc(t.alt)}">
      <figcaption>${esc(t.zone)}${t.snap ? " · photo spot" : ""}</figcaption></figure>
    <div class="table-detail-body">
      <p class="eyebrow">${esc(t.zone)}</p>
      <h3>${esc(t.name)}</h3>
      <p>${esc(t.vibe)}</p>
      ${busy ? `<p class="busy-note">Likely taken at peak today — reserve early or pick a neighbour.</p>` : ""}
      <div class="table-facts">
        <div><span>Seats</span><strong>${esc(t.capacity)}</strong></div>
        <div><span>Best light / time</span><strong>${esc(t.best)}</strong></div>
        <div><span>Order for the frame</span><strong>${esc(t.order)}</strong></div>
        <div><span>Status today</span><strong>${busy ? "Taken at some times today" : "Free to reserve"}</strong></div>
      </div>
      <button class="btn wide" type="button" id="reserveThisTable">Reserve ${esc(t.name)}</button>
    </div>`;
  $("#seatPreference").value = t.name;
  $("#selectedTableSummary").innerHTML =
    `Your table: <strong>${esc(t.name)}</strong> (${esc(t.zone.toLowerCase())}, ${esc(t.capacity)}) — change it on the floor plan.`;
  const party = document.querySelector('#reserveForm input[name="party_size"]');
  if (party) party.value = t.chairs >= 4 ? 4 : Math.max(1, t.chairs);
  $("#reserveThisTable").addEventListener("click", () => {
    toast(`${t.name} selected — pick a date and time`);
    $("#reserve").scrollIntoView({ behavior: "smooth" });
  });
  updateAvailabilityHead();
  try { updatePreorderSummary(); } catch { /* pre-order state not booted yet */ }
  if (window._availDate) loadAvailability(window._availDate);
  if (scrollToReserve) $("#reserve").scrollIntoView({ behavior: "smooth" });
}

/* ------------------------------------------------------------ menu chapters */
let MENU = [];
const visitList = new Map();
const CHAPTERS = [
  { category: "Signature", title: "Signature", intro: "The drinks people cross Agra for. Start here.",
    img: PX(312420, 1400), caption: "Poured at the bar", alt: "Espresso poured over cold milk and ice" },
  { category: "Coffee", title: "Coffee", intro: "House espresso blend, ceramic cups, chai spiced properly.",
    img: PX(302903, 1400), caption: "Rosetta, poured by hand", alt: "Latte art rosetta in a white cup on dark wood" },
  { category: "Cold & Matcha", title: "Cold & Matcha", intro: "Whisked, shaken and poured over clear ice.",
    img: PX(32713603, 1400), caption: "Matcha, whisked to order", alt: "Iced matcha latte beside a bamboo whisk" },
  { category: "Bakes & Desserts", title: "Bakes & Desserts", intro: "Small batches, baked before you wake up.",
    img: PX(35135152, 1400), caption: "First bakes of the day", alt: "Golden butter croissant beside a cup of coffee" },
  { category: "All-Day Kitchen", title: "All-Day Kitchen", intro: "Made to order, Jain and less-spicy on request.",
    img: PHOTOS["pasta.jpg"], caption: "Pasta, tossed to order", alt: "Creamy pasta plated in the cafe kitchen" },
];
function menuNote(m) {
  const notes = { "Taj Spanish Iced Latte": "condensed milk, cocoa finish", "Vietnamese Cold Brew": "dark, sweet, slow",
    "Basque Cheesecake": "caramelised top, molten centre", "Strawberry Matcha": "ceremonial matcha, strawberry milk",
    "Dirty Matcha": "grassy matcha, espresso edge", "Cold Brew Tonic": "orange peel, bright bitterness",
    "Butter Croissant": "laminated over two days" };
  return notes[m.item] || (m.category === "Coffee" ? "house blend · oat milk on request"
    : m.category === "All-Day Kitchen" ? "made to order" : "small batch · made to order");
}
function addButton(item) {
  const added = visitList.has(item);
  return `<button type="button" class="add-btn ${added ? "added" : ""}" data-add="${esc(item)}"
    aria-label="${added ? "Remove" : "Add"} ${esc(item)} ${added ? "from" : "to"} your list">${added ? "✓" : "+"}</button>`;
}
function renderMenu() {
  $("#menuRail").innerHTML = CHAPTERS.map((ch, ci) => {
    const items = MENU.filter((m) => m.category === ch.category)
      .sort((a, b) => (b.highlighted ? 1 : 0) - (a.highlighted ? 1 : 0));
    if (!items.length) return "";
    return `<article class="chapter" data-chapter="${esc(ch.category)}">
      <figure class="chapter-photo"><img src="${ch.img}" alt="${esc(ch.alt)}" loading="lazy">
        <figcaption>${esc(ch.caption)}</figcaption></figure>
      <div class="chapter-body">
        <p class="eyebrow">Chapter ${String(ci + 1).padStart(2, "0")}</p>
        <h3>${esc(ch.title)}</h3>
        <p class="chapter-intro">${esc(ch.intro)}</p>
        ${items.map((m) => `<div class="menu-row">
          <div><h4>${m.veg ? '<span class="veg-badge" title="Vegetarian" aria-label="Vegetarian"></span>' : ""}${esc(m.item)}${m.offer_price_paise ? `<span class="offer-badge">On offer</span>` : ""}${m.highlighted ? `<span class="highlight-badge">${esc(m.highlight_badge || "Highlighted")}</span>` : ""}${m.tag ? ` <span class="notes">· ${esc(m.tag)}</span>` : ""}</h4>
          <p>${esc(m.desc || "")}</p><p class="notes">${esc(menuNote(m))}</p></div>
          <span class="menu-price">${m.offer_price_paise ? `<span class="price-strike">₹${m.original_price}</span>` : ""}₹${m.price}</span>${addButton(m.item)}
        </div>`).join("")}
      </div></article>`;
  }).join("");
  bindAddButtons();
  updateRailProgress();
}
function bindAddButtons() {
  document.querySelectorAll("[data-add]").forEach((b) => {
    if (b._bound) return; b._bound = true;
    b.addEventListener("click", () => toggleListItem(b.dataset.add));
  });
}
function toggleListItem(name) {
  const item = MENU.find((m) => m.item === name); if (!item) return;
  if (visitList.has(name)) { visitList.delete(name); toast(`${name} removed from your list`); }
  else { visitList.set(name, item); toast(`${name} saved to your list`); }
  $("#listCount").textContent = visitList.size;
  $("#listToggle").setAttribute("aria-label", `Your list, ${visitList.size} item${visitList.size===1?"":"s"}`);
  document.querySelectorAll(`[data-add="${CSS.escape(name)}"]`).forEach((b) => {
    const added = visitList.has(name);
    b.classList.toggle("added", added); b.textContent = added ? "✓" : "+";
  });
  renderList();
}
function renderList() {
  const items = [...visitList.values()];
  $("#listItems").innerHTML = items.length ? items.map((m) => `
    <div class="list-item"><div><strong>${esc(m.item)}</strong><br><small class="muted">${esc(m.category)}</small></div>
    <div>₹${m.price} <button type="button" data-remove="${esc(m.item)}">Remove</button></div></div>`).join("")
    : "<p class='muted'>Tap + on any menu item to save it for your visit.</p>";
  $("#listTotal").textContent = items.length ? `Estimated total ₹${items.reduce((a, m) => a + m.price, 0)}` : "";
  document.querySelectorAll("[data-remove]").forEach((b) =>
    b.addEventListener("click", () => toggleListItem(b.dataset.remove)));
}
function updateRailProgress() {
  const rail = $("#menuRail"), bar = $("#railProgress");
  if (!rail || !bar) return;
  const max = rail.scrollWidth - rail.clientWidth;
  const ratio = max > 0 ? rail.scrollLeft / max : 0;
  const width = Math.max(10, (rail.clientWidth / Math.max(rail.scrollWidth, 1)) * 100);
  bar.style.width = width + "%";
  bar.style.marginLeft = (ratio * (100 - width)) + "%";
}

/* Dish highlight: owner-picked dish takes the signature section. */
function renderHighlightSignature(hl) {
  if (!hl || !hl.item) return;
  const it = hl.item;
  const img = $("#sigImg");
  if (img && it.img) { img.src = photoFor(it.img); img.alt = it.name; }
  const eyebrow = $("#sigEyebrow");
  if (eyebrow) eyebrow.textContent = `03 · ${hl.badge_text || "Owner's pick"}`;
  const title = $("#sigTitle");
  if (title) title.textContent = it.name;
  const desc = $("#sigDesc");
  if (desc && it.description) desc.textContent = it.description;
  const price = $("#sigPrice");
  if (price) price.innerHTML = it.offer_price_paise
    ? `<span class="price-strike">₹${it.original_price_rupees}</span>₹${it.price_rupees}`
    : `₹${it.price_rupees}`;
  const add = $("#sigAdd");
  if (add) { add.dataset.add = it.name; add._bound = false; bindAddButtons(); }
}

/* ------------------------------------------------------------ data loading */
async function loadCafe() {
  $("#menuRail").innerHTML = '<div class="shimmer"></div><div class="shimmer"></div>';
  let data;
  try {
    data = await api("/api/cafe");
  } catch (e) {
    const retry = `<div class="retry-box"><span>${esc(e.message)}</span>
      <button class="btn small" type="button" onclick="loadCafe()">Retry</button></div>`;
    $("#menuRail").innerHTML = retry;
    $("#offersGrid").innerHTML = retry;
    $("#availability").innerHTML = retry;
    return;
  }
  MENU = data.menu.map((m) => ({ ...m, img: photoFor(m.img) }));
  window._highlight = data.highlight || null;
  renderHighlightSignature(data.highlight);
  renderMenu();
  renderOffers(data.offers, data.sale);
  $("#timeSelect").innerHTML = data.time_slots.map((t) => `<option>${t}</option>`).join("");
  const dateInput = document.querySelector('#reserveForm input[name="date"]');
  // Cafe time (IST), not UTC: at 3 AM IST the UTC date is still yesterday,
  // which let people pick a past date. en-CA gives YYYY-MM-DD.
  window._bookingPolicy = data.booking_policy || { window_days: 7, token_small_paise: 30000, token_large_paise: 50000 };
  const todayIst = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (!dateInput.value || dateInput.value < todayIst) dateInput.value = todayIst;
  dateInput.min = todayIst;
  const maxD = new Date(todayIst + "T12:00:00");
  maxD.setDate(maxD.getDate() + window._bookingPolicy.window_days);
  dateInput.max = maxD.toLocaleDateString("en-CA");
  updatePolicyNote();
  loadAvailability(dateInput.value);
  if (!dateInput.dataset.bound) { dateInput.dataset.bound = "1";
    const onDate = () => { updatePolicyNote(); loadAvailability(dateInput.value); };
    dateInput.addEventListener("change", onDate);
    dateInput.addEventListener("input", onDate); }
  document.querySelector('#reserveForm input[name="party_size"]')
    .addEventListener("input", updatePolicyNote);
}
function loadRazorpayCheckout(created, onPaid, description) {
  return new Promise((resolve, reject) => {
    const open = () => {
      const rz = new Razorpay({ key: created.key_id, amount: created.amount_paise,
        currency: "INR", order_id: created.razorpay_order_id, name: "Brew & Bean",
        description: description || "Table-only booking token (adjusted in bill)",
        handler: async (resp) => { try { await onPaid(resp); resolve(); } catch(e){ reject(e); } },
        modal: { ondismiss: () => reject(new Error("Payment cancelled — your seat is still held for the rest of the 10 minutes; after that it is released.")) } });
      rz.open();
    };
    if (window.Razorpay) return open();
    const sc = document.createElement("script");
    sc.src = "https://checkout.razorpay.com/v1/checkout.js";
    sc.onload = open; sc.onerror = () => reject(new Error("Could not load payment page."));
    document.head.appendChild(sc);
  });
}
function updatePolicyNote(syncSummary = true) {
  const note = $("#reservePolicyNote"); if (!note) return;
  const dateInput = document.querySelector('#reserveForm input[name="date"]');
  const party = Number(document.querySelector('#reserveForm input[name="party_size"]')?.value || 2);
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const pol = window._bookingPolicy || { token_small_paise: 30000, token_large_paise: 50000 };
  /* Table + food: no token at all, on any date — the food payment itself
     confirms the seat. The token exists only for future table-only bookings. */
  let hasFood = false;
  try { hasFood = !!$("#addFoodToggle")?.checked && preorderLines().length > 0; } catch { /* pre-order state not ready yet */ }
  const holdCopy = "Your seat is held for 10 minutes while you order and pay; if the hold expires, the seat is released.";
  if (hasFood) {
    note.textContent = `No table charge — your food payment confirms the seat. Food payment is non-refundable. ${holdCopy}`;
  } else if (!dateInput.value || dateInput.value <= today) {
    note.textContent = `Free booking for today — no token needed. ${holdCopy}`;
  } else {
    const amt = (party <= 4 ? pol.token_small_paise : pol.token_large_paise) / 100;
    note.textContent = `₹${amt} token for this future table-only booking, adjusted in your bill. ` +
      `Token refund on cancellation at least 2 hours before — that refund applies to the token only. ${holdCopy}`;
  }
  if (syncSummary) updatePreorderSummary();
}

/* --------------------------------- pre-order (table + food, no token) */
const money = (paise) => "₹" + (Number(paise || 0) / 100).toLocaleString("en-IN",
  { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });
/* Food payment is non-refundable always — pre-order and QR alike, including
   on cancellation. Only a table-only token can be refunded (cancel ≥2h),
   and that refund applies to the token only. */
const FOOD_REFUND_COPY = "Food payment is non-refundable. Cancelling the booking does not refund the food payment.";
const TOKEN_REFUND_COPY = "Token refund on cancellation at least 2 hours before — that refund applies to the token only.";
const NO_TABLE_CHARGE_COPY = "No table charge — your food payment confirms the seat.";
function hasFoodPayment(r) {
  if (!r) return false;
  if (r._hasFood) return true; // set locally when this checkout included food
  const food = r.food || (r.preorder && r.preorder.food) || null;
  if (food && (food.subtotal_paise || food.total_paise)) return true;
  const items = (r.preorder && r.preorder.items) || r.preorder_items || [];
  return items.length > 0;
}
function refundCopyFor(r) {
  const parts = [];
  if (hasFoodPayment(r)) parts.push(FOOD_REFUND_COPY);
  if (r && r.token_amount_paise) parts.push(TOKEN_REFUND_COPY);
  return parts.join(" ");
}
let preorderMenu = null;        // [{id,name,price_paise,category}]
let preorderGstRate = 0.05;
let preorderMenuLoading = false;
const preorderCart = new Map(); // menu_item_id -> qty
let appliedCoupon = "";         // exactly one coupon, ever
let preorderPreview = null;     // server-priced pre-order bill
let preorderPreviewKey = "";
let preorderPreviewSeq = 0;
let preorderCouponChecking = false;

function safeCustomer() {
  try { return currentCustomer; } catch { return null; } // TDZ before auth boot
}
function welcomeCoupon() {
  const c = safeCustomer();
  return (c && c.welcome_coupon) || null;
}
function welcomeUsable(w) {
  return !!w && !!w.code && !/used|redeem|expired|revoked/i.test(String(w.status || ""));
}
function welcomeTerms(w) {
  return `${w.percent}% off${w.cap_paise ? ` up to ${money(w.cap_paise)}` : ""}`;
}
function copyCode(code) {
  if (navigator.clipboard) {
    navigator.clipboard.writeText(code)
      .then(() => toast(`Code ${code} copied`))
      .catch(() => toast(`Your code is ${code}`));
  } else toast(`Your code is ${code}`);
}

/* Offers-band note + pre-order hint, refreshed whenever sign-in state changes. */
function updateWelcomeHints() {
  const c = safeCustomer();
  const w = welcomeCoupon();
  const note = $("#welcomeOffersNote");
  if (note) {
    if (!c) { note.classList.add("hidden"); note.textContent = ""; }
    else {
      note.classList.remove("hidden");
      note.innerHTML = welcomeUsable(w)
        ? `Signed in as ${esc(c.name)} — your welcome coupon <strong>${esc(w.code)}</strong> (${esc(welcomeTerms(w))}) is waiting in your account. One coupon per order.`
        : `Signed in as ${esc(c.name)} — owner coupon codes above apply at checkout, one per order.`;
    }
  }
  const hint = $("#preorderWelcomeHint");
  if (hint) {
    hint.innerHTML = welcomeUsable(w)
      ? `Your welcome coupon <strong>${esc(w.code)}</strong> (${esc(welcomeTerms(w))}) can be used here. <button type="button" class="link-btn" id="useWelcomeCoupon">Use it</button>`
      : (c ? "" : "Sign in and your welcome coupon, if you have one, will show here.");
    const btn = $("#useWelcomeCoupon");
    if (btn) btn.addEventListener("click", () => {
      $("#preorderCoupon").value = w.code;
      applyPreorderCoupon();
    });
  }
}

async function loadPreorderMenu() {
  if (preorderMenu || preorderMenuLoading) return;
  preorderMenuLoading = true;
  try {
    const data = await api("/api/order/menu");
    preorderMenu = data.items || [];
    preorderGstRate = data.gst_rate ?? 0.05;
    renderPreorderMenu();
  } catch (e) {
    $("#preorderMenu").innerHTML =
      `<div class="retry-box"><span>${esc(e.message)}</span>
       <button class="btn small" type="button" id="preorderRetry">Retry</button></div>`;
    $("#preorderRetry").addEventListener("click", loadPreorderMenu);
  } finally {
    preorderMenuLoading = false;
    updatePreorderSummary();
  }
}
function renderPreorderMenu() {
  const cats = [...new Set(preorderMenu.map((m) => m.category || "Menu"))];
  $("#preorderMenu").innerHTML = cats.map((cat) => `
    <p class="preorder-cat">${esc(cat)}</p>
    ${preorderMenu.filter((m) => (m.category || "Menu") === cat).map((m) => `
      <div class="preorder-row">
        <span class="preorder-name">${esc(m.name)}${m.highlighted ? `<span class="highlight-badge">${esc(m.highlight_badge || "Highlighted")}</span>` : ""}<small>${m.offer_price_paise ? `<span class="price-strike">${money(m.original_price_paise)}</span>` : ""}${money(m.price_paise)}</small></span>
        <span class="qty-stepper">
          <button type="button" data-pre-dec="${m.id}" aria-label="Remove one ${esc(m.name)}">−</button>
          <span data-pre-qty="${m.id}">${preorderCart.get(m.id) || 0}</span>
          <button type="button" data-pre-inc="${m.id}" aria-label="Add one ${esc(m.name)}">+</button>
        </span>
      </div>`).join("")}`).join("");
  const setQty = (id, qty) => {
    qty = Math.max(0, Math.min(20, qty));
    if (qty) preorderCart.set(id, qty); else preorderCart.delete(id);
    const el = document.querySelector(`[data-pre-qty="${id}"]`);
    if (el) el.textContent = qty;
    updatePreorderSummary();
    if (appliedCoupon) refreshPreorderPreview();
  };
  document.querySelectorAll("[data-pre-inc]").forEach((b) =>
    b.addEventListener("click", () =>
      setQty(+b.dataset.preInc, (preorderCart.get(+b.dataset.preInc) || 0) + 1)));
  document.querySelectorAll("[data-pre-dec]").forEach((b) =>
    b.addEventListener("click", () =>
      setQty(+b.dataset.preDec, (preorderCart.get(+b.dataset.preDec) || 0) - 1)));
}
function preorderLines() {
  if (!preorderMenu) return [];
  return [...preorderCart.entries()]
    .map(([id, qty]) => ({ item: preorderMenu.find((m) => m.id === id), qty }))
    .filter((l) => l.item && l.qty > 0);
}
/* Server-priced coupon preview: eligible items, min/cap/full rules and
   GST come from /api/checkout/coupon-preview, which shares its pricing
   function with checkout creation. No local discount estimate. */
function preorderCartKey(code = appliedCoupon) {
  return code + "|" + preorderLines()
    .map((l) => `${l.item.id}:${l.qty}`).sort().join(",");
}
function syncPreorderCouponButtons() {
  const input = $("#preorderCoupon");
  const applyBtn = $("#preorderCouponApply");
  const removeBtn = $("#preorderCouponRemove");
  if (!input || !applyBtn || !removeBtn) return;
  const entered = input.value.trim().toUpperCase();
  const applied = !!appliedCoupon && entered === appliedCoupon
    && !!preorderPreview && preorderPreviewKey === preorderCartKey();
  applyBtn.textContent = preorderCouponChecking ? "Checking…"
    : applied ? "Applied ✓" : "Apply";
  applyBtn.classList.toggle("applied", applied);
  applyBtn.disabled = preorderCouponChecking;
  removeBtn.classList.toggle("hidden", !appliedCoupon);
  removeBtn.disabled = preorderCouponChecking;
}
async function refreshPreorderPreview() {
  if (!appliedCoupon) return null;
  const lines = preorderLines();
  const m = $("#preorderCouponMsg");
  if (!lines.length) {
    appliedCoupon = ""; preorderPreview = null; preorderPreviewKey = "";
    $("#preorderCoupon").value = "";
    msg(m, "Coupon removed — add an item, then apply it again.", false);
    updatePreorderSummary();
    return null;
  }
  if (!safeCustomer()) {
    const failed = appliedCoupon;
    appliedCoupon = ""; preorderPreview = null; preorderPreviewKey = "";
    $("#preorderCoupon").value = failed;
    msg(m, "Please sign in with your phone to check a coupon.", false);
    updatePreorderSummary();
    return null;
  }
  const key = preorderCartKey();
  const seq = ++preorderPreviewSeq;
  preorderCouponChecking = true;
  syncPreorderCouponButtons();
  updatePreorderSummary();
  try {
    const preview = await post("/api/checkout/coupon-preview", {
      items: lines.map((l) => ({ menu_item_id: l.item.id, qty: l.qty })),
      coupon_code: appliedCoupon,
    });
    if (seq !== preorderPreviewSeq) return null;
    preorderPreview = preview;
    preorderPreviewKey = key;
    msg(m, `Coupon ${appliedCoupon} applied — you save ${money(preview.discount_paise)}.`, true);
    return preview;
  } catch (e) {
    if (seq !== preorderPreviewSeq) return null;
    const failed = appliedCoupon;
    appliedCoupon = ""; preorderPreview = null; preorderPreviewKey = "";
    $("#preorderCoupon").value = failed; // visible for correction, not applied
    msg(m, e.message, false);
    return null;
  } finally {
    if (seq === preorderPreviewSeq) {
      preorderCouponChecking = false;
      updatePreorderSummary();
    }
  }
}
/* Token only for a future table-only booking. With food there is no table
   charge at all — the food payment confirms the seat. */
function bookingTokenPaise(date, party, hasFood) {
  if (hasFood) return 0;
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (!date || date <= today) return 0;
  const pol = window._bookingPolicy || { token_small_paise: 30000, token_large_paise: 50000 };
  return party <= 4 ? pol.token_small_paise : pol.token_large_paise;
}
/* Checkout offer hint: cart qualifies for a live coupon, or is near
   its minimum order. Eligible subtotal mirrors server rules. */
function eligibleSubtotal(offer, lines) {
  const type = offer.eligible_type || "all";
  return lines.reduce((s, l) => {
    const ok = type === "all"
      || (type === "items" && (offer.eligible_item_ids || []).includes(l.item.id))
      || (type === "categories" && (offer.eligible_categories || [])
          .some((c) => c.toLowerCase() === String(l.item.category || "").toLowerCase()));
    return ok ? s + l.item.price_paise * l.qty : s;
  }, 0);
}
function updateOfferHint(lines, subtotal) {
  const hint = $("#preorderOfferHint");
  if (!hint) return;
  const offers = window._offers || [];
  let text = "";
  if (subtotal > 0 && offers.length) {
    const scored = offers.map((o) => ({ o, elig: eligibleSubtotal(o, lines) }))
      .filter((x) => x.elig > 0)
      .sort((a, b) => (a.o.min_order_paise || 0) - (b.o.min_order_paise || 0));
    const ready = scored.find((x) => subtotal >= (x.o.min_order_paise || 0));
    if (ready && appliedCoupon !== ready.o.coupon_code) {
      text = `Your order qualifies for ${ready.o.coupon_code} — ${ready.o.terms || ready.o.title}. Apply it above (one coupon per booking).`;
    } else if (!ready && scored.length) {
      const near = scored[0];
      const more = (near.o.min_order_paise || 0) - subtotal;
      if (more > 0) text = `Add ${money(more)} more to use ${near.o.coupon_code} (${near.o.terms || near.o.title}).`;
    }
  }
  hint.textContent = text;
  hint.classList.toggle("hidden", !text);
}
function updatePreorderSummary() {
  const box = $("#preorderSummary");
  const submitBtn = $("#reserveSubmit");
  if (!box || !submitBtn) return;
  const date = document.querySelector('#reserveForm input[name="date"]')?.value;
  const party = Number(document.querySelector('#reserveForm input[name="party_size"]')?.value || 2);
  const addFood = $("#addFoodToggle")?.checked;
  const lines = addFood ? preorderLines() : [];
  const subtotal = lines.reduce((s, l) => s + l.item.price_paise * l.qty, 0);
  const hasFood = subtotal > 0;
  const token = bookingTokenPaise(date, party, hasFood);
  const previewCurrent = !!appliedCoupon && !!preorderPreview
    && preorderPreviewKey === preorderCartKey();
  const discount = previewCurrent ? preorderPreview.discount_paise : 0;
  const gst = subtotal ? (previewCurrent ? preorderPreview.gst_paise
    : Math.round(subtotal * preorderGstRate)) : 0;
  /* Table + food payable = food subtotal − one coupon + GST. No token.
     Table-only future payable = the token. The server's amount_payable
     is the final truth shown again before payment. */
  const payable = hasFood ? (previewCurrent ? preorderPreview.total_paise
    : subtotal + gst) : token;
  const needsCheckout = token > 0 || subtotal > 0;
  const couponPending = !!appliedCoupon && subtotal > 0 && !previewCurrent;

  const rows = [];
  if (token) rows.push(`<div class="summary-row"><span>Booking token <small>(future table-only booking, adjusted in your bill)</small></span><span>${money(token)}</span></div>`);
  if (subtotal) {
    rows.push(`<div class="summary-row"><span>Food (${lines.reduce((s, l) => s + l.qty, 0)} item${lines.length > 1 ? "s" : ""})</span><span>${money(subtotal)}</span></div>`);
    if (appliedCoupon) rows.push(previewCurrent
      ? `<div class="summary-row"><span>Coupon ${esc(appliedCoupon)}</span><span>−${money(discount)}</span></div>`
      : `<div class="summary-row"><span>Coupon ${esc(appliedCoupon)}</span><span class="muted">Checking…</span></div>`);
    rows.push(`<div class="summary-row"><span>GST (${Math.round(preorderGstRate * 100)}%)</span><span>${money(gst)}</span></div>`);
    rows.push(`<div class="summary-row"><span>${NO_TABLE_CHARGE_COPY}</span><span>${money(0)}</span></div>`);
  }
  updateOfferHint(lines, subtotal);
  box.innerHTML = rows.length
    ? rows.join("") +
      `<div class="summary-row total"><span>Payable now</span><span>${money(payable)}</span></div>`
    : `<p class="muted">Add an item and the total appears here — food, one coupon and GST, with no table charge. Your food payment confirms the seat.</p>`;
  updatePolicyNote(false);

  syncPreorderCouponButtons();
  if (couponPending) {
    submitBtn.disabled = true;
    submitBtn.textContent = "Checking coupon…";
  } else if (submitBtn.textContent === "Checking coupon…") {
    submitBtn.disabled = false;
    submitBtn.textContent = !needsCheckout ? "Confirm reservation"
      : `Continue to pay ${money(payable)}`;
  } else if (!submitBtn.disabled) {
    submitBtn.textContent = !needsCheckout ? "Confirm reservation"
      : `Continue to pay ${money(payable)}`;
  }
}
async function applyPreorderCoupon() {
  const input = $("#preorderCoupon");
  const code = input.value.trim().toUpperCase();
  const m = $("#preorderCouponMsg");
  if (!code) {
    preorderPreviewSeq++;
    preorderCouponChecking = false;
    const hadCoupon = !!appliedCoupon;
    appliedCoupon = ""; preorderPreview = null; preorderPreviewKey = "";
    msg(m, hadCoupon ? "Coupon removed." : "Enter a coupon code first.", hadCoupon);
    input.value = "";
    updatePreorderSummary();
    return;
  }
  if (!preorderLines().length) {
    msg(m, "Add an item first, then apply the coupon.", false);
    return;
  }
  const replaced = appliedCoupon && appliedCoupon !== code ? appliedCoupon : "";
  appliedCoupon = code;
  preorderPreview = null; preorderPreviewKey = "";
  input.value = appliedCoupon;
  const preview = await refreshPreorderPreview();
  if (preview && replaced) {
    msg(m, `Only one coupon per booking — ${code} replaced ${replaced}. You save ${money(preview.discount_paise)}.`, true);
  }
}
function removePreorderCoupon() {
  preorderPreviewSeq++;
  preorderCouponChecking = false;
  appliedCoupon = ""; preorderPreview = null; preorderPreviewKey = "";
  $("#preorderCoupon").value = "";
  msg($("#preorderCouponMsg"), "Coupon removed.", true);
  updatePreorderSummary();
}
/* --------------------------------- sale surfacing (offers impossible
   to miss): strip under hero, hero pill, offers cards, menu rail.
   Data: /api/cafe sale feed {dish_offers, coupons}. No live offers =
   no strip, hero keeps its quiet line. Classy: hairlines, serif,
   real photos — no stickers or gradients. */
function saleDishCard(d, cta) {
  return `<article class="sale-card" role="listitem">
    <img src="${esc(photoFor(d.img))}" alt="${esc(d.name)}" loading="lazy" decoding="async">
    <div class="sale-card-body">
      <p class="sale-kicker">Dish offer${d.highlighted ? " · " + esc(d.highlight_badge || "Owner's pick") : ""}</p>
      <h3>${esc(d.name)}</h3>
      <p class="sale-price"><span class="price-strike">${money(d.original_price_paise)}</span><strong>${money(d.price_paise)}</strong>
        <span class="sale-save">save ${money(d.save_paise)} (${d.save_percent}%)</span></p>
      <p class="sale-terms">Till ${esc(humanDate(d.ends_on))} · no code needed, price already cut</p>
      ${cta || `<a class="sale-cta" href="#menu">See it on the menu</a>
      <a class="sale-cta quiet" href="#reserve">Reserve &amp; pre-order</a>`}
    </div></article>`;
}
function saleCouponCard(o, cta) {
  const eligible = o.eligible_type === "items" && (o.eligible_item_names || []).length
    ? `On ${o.eligible_item_names.join(", ")}`
    : o.eligible_type === "categories" && (o.eligible_categories || []).length
      ? `On ${o.eligible_categories.join(", ")}` : "On the whole menu";
  return `<article class="sale-card coupon" role="listitem">
    <div class="sale-card-body">
      <p class="sale-kicker">Coupon</p>
      <h3>${esc(o.terms || o.title)}</h3>
      <p class="sale-terms">${esc(eligible)}${o.min_order_paise ? ` · min order ${money(o.min_order_paise)}` : ""}${o.max_discount_paise ? ` · up to ${money(o.max_discount_paise)} off` : ""} · till ${esc(humanDate(o.ends_on))}</p>
      <div class="offer-code"><span class="code">${esc(o.coupon_code)}</span>
      <button type="button" class="copy-btn dark" data-copy="${esc(o.coupon_code)}">Copy code</button></div>
      ${cta || `<a class="sale-cta" href="#reserve">Reserve &amp; use it</a>`}
    </div></article>`;
}
function bindCopyButtons(root) {
  (root || document).querySelectorAll("[data-copy]").forEach((b) => {
    if (b._bound) return; b._bound = true;
    b.addEventListener("click", () => copyCode(b.dataset.copy));
  });
}
function renderSale(sale) {
  const dish = (sale && sale.dish_offers) || [];
  const coupons = (sale && sale.coupons) || window._offers || [];
  window._sale = { dish_offers: dish, coupons };
  const strip = $("#saleStrip");
  const dismissBtn = $("#saleDismiss");
  if (dismissBtn && !dismissBtn._bound) {
    dismissBtn._bound = true;
    dismissBtn.addEventListener("click", () => {
      try { sessionStorage.setItem("cafeflow-sale-dismissed", "1"); } catch { /* ignore */ }
      strip.classList.add("hidden");
    });
  }
  let dismissed = false;
  try { dismissed = sessionStorage.getItem("cafeflow-sale-dismissed") === "1"; } catch { /* private mode */ }
  if (strip) {
    const show = (dish.length || coupons.length) && !dismissed;
    strip.classList.toggle("hidden", !show);
    if (show) {
      $("#saleRail").innerHTML =
        dish.map((d) => saleDishCard(d)).join("") +
        coupons.map((o) => saleCouponCard(o)).join("");
      bindCopyButtons(strip);
    }
  }
  const hero = $("#heroOffer");
  if (hero) {
    if (dish.length) {
      const d = dish[0];
      hero.textContent = `Sale: ${d.name} ${money(d.price_paise)}, was ${money(d.original_price_paise)} — till ${humanDate(d.ends_on)}`;
      hero.href = "#offers";
    } else if (coupons.length) {
      const o = coupons[0];
      hero.textContent = `${o.terms || o.title} — code ${o.coupon_code} (till ${humanDate(o.ends_on)})`;
      hero.href = "#offers";
    } else {
      hero.textContent = "Fresh coffee, warm croissants, quiet corners.";
      hero.href = "#menu";
    }
  }
  renderOnOfferRail(dish);
}
function renderOnOfferRail(dish) {
  const rail = $("#onOfferRail");
  if (!rail) return;
  rail.classList.toggle("hidden", !dish.length);
  rail.innerHTML = dish.length ? `
    <div class="on-offer-head"><h3>On offer today</h3>
    <p class="muted">Owner's price cuts — already applied, no code needed.</p></div>
    <div class="sale-rail">${dish.map((d) => {
      const item = MENU.find((m) => m.item === d.name);
      return saleDishCard(d, item
        ? `<button type="button" class="sale-cta as-btn" data-add="${esc(d.name)}">Add to your list</button>`
        : `<a class="sale-cta" href="#reserve">Reserve &amp; pre-order</a>`);
    }).join("")}</div>` : "";
  bindAddButtons();
}
function renderOffers(offers, sale) {
  window._offers = offers || [];
  const dish = (sale && sale.dish_offers) || [];
  $("#offersGrid").innerHTML = (dish.length || (offers || []).length)
    ? (dish.length ? `<div class="sale-rail offers-rail">${dish.map((d) => saleDishCard(d,
        `<a class="sale-cta light" href="#reserve">Reserve &amp; pre-order</a>`)).join("")}</div>` : "") +
      (offers || []).map((o) => `
    <div class="offer-row"><h3>${esc(o.title)}</h3>
     ${o.terms ? `<p class="offer-terms">${esc(o.terms)}</p>` : ""}
     <div class="offer-code"><span class="code">${esc(o.coupon_code)}</span>
     <button type="button" class="copy-btn" data-copy="${esc(o.coupon_code)}">Copy code</button></div>
     <small>${esc(o.eligible_type === "items" && (o.eligible_item_names || []).length
       ? "On " + o.eligible_item_names.join(", ")
       : o.eligible_type === "categories" && (o.eligible_categories || []).length
         ? "On " + o.eligible_categories.join(", ") : "On the whole menu")}${o.min_order_paise ? ` · min order ${money(o.min_order_paise)}` : ""}${o.max_discount_paise ? ` · up to ${money(o.max_discount_paise)} off` : ""} · valid till ${esc(humanDate(o.ends_on))} · one coupon per bill · code set by the owner, never by the system</small>
     <a class="sale-cta light" href="#reserve">Reserve &amp; use it</a></div>`).join("")
    : `<div class="offer-row"><h3>No live offers right now.</h3><small>The Spanish latte is still here.</small></div>`;
  bindCopyButtons($("#offersGrid"));
  renderSale(sale || { dish_offers: [], coupons: offers || [] });
}
function istNowMinutes() {
  if (window.__mockIstMinutes != null) return window.__mockIstMinutes;
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata",
    hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(new Date());
  const h = Number(parts.find(p=>p.type==="hour").value) % 24;
  const m = Number(parts.find(p=>p.type==="minute").value);
  return h*60+m;
}
const SLOT_LEAD_MIN = 30;
function slotIsPast(date, time) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (date !== today) return false;
  const [h,m] = time.split(":").map(Number);
  return h*60+m <= istNowMinutes() + SLOT_LEAD_MIN;
}
async function loadAvailability(date, opts = {}) {
  window._availDate = date;
  updateAvailabilityHead(date);
  let data;
  try {
    data = await api("/api/availability?date=" + date + "&table=" + selectedTable.id);
  } catch (e) {
    $("#availability").innerHTML = '<div class="retry-box"><span>' + esc(e.message) + '</span>' +
      '<button class="btn small" type="button" onclick="loadAvailability(\'' + date + '\')">Retry</button></div>';
    return;
  }
  const todayStr = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  if (date === todayStr) {
    $("#pulseSlots").textContent = data.tables_available > 0
      ? data.tables_available + " of " + data.tables_total + " tables available today"
      : "Tables full today \u2014 walk-ins welcome";
    const takenToday = new Set(data.slots.flatMap((x) => x.taken_tables || []));
    if ([...takenToday].sort().join() !== [...busyTables].sort().join()) {
      busyTables = takenToday;
      renderFloorPlan();
    }
  }
  let chosen = opts.clearSelection ? "" : $("#timeSelect").value;
  const state = data.slots.map((s) => ({ ...s, past: slotIsPast(date, s.time),
    free: !slotIsPast(date, s.time) && s.table_free !== false && s.covers_left > 0 }));
  if (opts.clearSelection) { $("#timeSelect").selectedIndex = -1; }
  else if (!state.some((s) => s.time === chosen && s.free)) {
    const next = state.find((s) => s.free);
    if (next) { chosen = next.time; $("#timeSelect").value = chosen; }
  }
  [...$("#timeSelect").options].forEach((o) => {
    const st = state.find((s) => s.time === o.value);
    o.disabled = !st || !st.free;
  });
  $("#availability").innerHTML = state.map((s) => {
    const mine = opts.bookedTime === s.time;
    const label = mine ? "Booked by you" : s.past ? "Past" : (s.free ? "Free" : "Taken");
    return '<button type="button" data-slot="' + s.time + '" ' + (s.free ? "" : "disabled aria-disabled=\"true\"") +
      ' aria-pressed="' + (chosen === s.time && s.free) + '" class="' + (chosen === s.time && s.free ? "selected" : "") + (s.past ? " past" : "") + (mine ? " mine" : "") +
      '" aria-label="' + s.time + ", " + selectedTable.name + " " + label.toLowerCase() + '">' +
      s.time + "<small>" + label + "</small></button>";
  }).join("");
  document.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => {
    $("#timeSelect").value = b.dataset.slot;
    document.querySelectorAll("[data-slot]").forEach((x) => {
      x.classList.toggle("selected", x === b);
      x.setAttribute("aria-pressed", String(x === b));
    });
  }));
}


/* Hold countdown: server hold_expires_at is naive IST; parse it as +05:30.
   Updates every [data-hold-countdown] (token step + pending card). */
function holdDeadline(r) {
  const raw = r.hold_expires_at;
  if (raw) {
    const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(raw) ? raw : raw + "+05:30");
    if (!isNaN(d)) return d.getTime();
  }
  return Date.now() + (r.confirm_within_minutes || 10) * 60000;
}
function startHoldCountdown(r, onExpire) {
  const deadline = holdDeadline(r);
  const tick = () => {
    const left = Math.max(0, Math.round((deadline - Date.now()) / 1000));
    const text = "Seat held for " + Math.floor(left / 60) + ":" +
      String(left % 60).padStart(2, "0") + " — expiry releases the seat";
    document.querySelectorAll("[data-hold-countdown]").forEach((el) => {
      el.textContent = text;
    });
    if (left <= 0) { clearInterval(timer); onExpire(); }
  };
  const timer = setInterval(tick, 250);
  tick();
  return () => clearInterval(timer);
}
function foodBreakdownHtml(food) {
  if (!food) return "";
  const rows = [];
  if (food.subtotal_paise) rows.push(`<div class="summary-row"><span>Food</span><span>${money(food.subtotal_paise)}</span></div>`);
  if (food.discount_paise) rows.push(`<div class="summary-row"><span>Coupon ${esc(food.coupon_code || "")}</span><span>−${money(food.discount_paise)}</span></div>`);
  if (food.gst_paise) rows.push(`<div class="summary-row"><span>GST</span><span>${money(food.gst_paise)}</span></div>`);
  if (rows.length) rows.push(`<div class="summary-row"><span>${NO_TABLE_CHARGE_COPY}</span><span>${money(0)}</span></div>`);
  return rows.length ? `<div class="preorder-summary">${rows.join("")}</div>` : "";
}
function showPendingCard(r, seatPreference) {
  const card = $("#confirmationCard"); if (!card) return;
  /* Server amount_payable is the truth for what is charged now. */
  const payable = r.amount_payable_paise ?? r.token_amount_paise;
  const refundCopy = refundCopyFor(r);
  card.innerHTML = `
    <p class="eyebrow">Seat held for 10 minutes</p>
    <h3>${esc(seatPreference || ("Table " + (r.table_code || "")))}</h3>
    <div class="confirmation-facts">
      <div class="fact-full"><span>Date</span><strong>${esc(dateLabel(r.date))}</strong></div>
      <div><span>Time</span><strong>${esc(r.time)}</strong></div>
      <div><span>Guests</span><strong>${esc(r.party_size)}</strong></div>
      <div><span>Hold reference</span><strong>${esc(r.confirmation_code)}</strong></div>
      ${r.token_amount_paise ? `<div><span>Booking token (table-only)</span><strong>${money(r.token_amount_paise)}</strong></div>` : ""}
      ${payable != null ? `<div><span>Payable now</span><strong>${money(payable)}</strong></div>` : ""}
    </div>
    ${foodBreakdownHtml(r.food)}
    ${refundCopy ? `<p class="refund-copy">${esc(refundCopy)}</p>` : ""}
    <p class="not-confirmed">Not confirmed yet. Your seat is held for 10 minutes while you pay — if the hold expires, the seat is released.</p>`;
  card.classList.remove("hidden");
}
function showExpiredCard(r) {
  const card = $("#confirmationCard"); if (!card) return;
  card.innerHTML = `
    <p class="eyebrow">Hold expired</p>
    <h3>Seat released</h3>
    <p class="muted">Your 10-minute hold expired before payment was completed, so the seat for ${esc(r.confirmation_code)} was released. No charge was made.</p>
    <button class="btn small" type="button" id="bookAgainBtn">Book again</button>`;
  card.classList.remove("hidden");
  $("#bookAgainBtn").addEventListener("click", () => {
    card.classList.add("hidden");
    $("#reserveForm").scrollIntoView({ behavior: "smooth" });
  });
}

function preorderSummaryHtml(r) {
  const pre = r.preorder || r.preorder_order || r.food_order || r.order || null;
  const items = (pre && pre.items) || r.preorder_items || [];
  const food = r.food || (pre && pre.food) || null;
  if (!items.length && !food) return "";
  const itemRows = items.map((i) =>
    `<div class="summary-row"><span>${i.qty} × ${esc(i.name || i.item || "")}</span>${
      i.price_paise != null ? `<span>${money(i.price_paise * i.qty)}</span>` : ""}</div>`).join("");
  const foodTotal = food?.total_paise ?? pre?.total_paise;
  return `<div class="preorder-confirmed">
    <p class="preorder-head">Pre-order — fired when you check in</p>
    ${itemRows}
    ${foodBreakdownHtml(food)}
    ${foodTotal != null ? `<div class="summary-row total"><span>Food total paid</span><span>${money(foodTotal)}</span></div>` : ""}
  </div>`;
}
function showConfirmation(r, seatPreference) {
  const card = $("#confirmationCard"); if (!card) return;
  const token = r.token_amount_paise
    ? `<div><span>Token (table-only)</span><strong>${money(r.token_amount_paise)} paid</strong></div>` : "";
  const paid = r.amount_paid_paise ?? r.amount_payable_paise;
  const refundCopy = refundCopyFor(r);
  card.innerHTML = `
    <p class="eyebrow">Table reserved</p>
    <h3>${esc(seatPreference || ("Table " + (r.table_code || "")))}</h3>
    <div class="confirmation-facts">
      <div class="fact-full"><span>Date</span><strong>${esc(dateLabel(r.date))}</strong></div>
      <div><span>Time</span><strong>${esc(r.time)}</strong></div>
      <div><span>Guests</span><strong>${esc(r.party_size)}</strong></div>
      <div><span>Booking reference</span><strong>${esc(r.confirmation_code)}</strong></div>
      ${token}
      ${paid ? `<div><span>Paid online</span><strong>${money(paid)}</strong></div>` : ""}
    </div>
    ${preorderSummaryHtml(r)}
    ${r.checkin_pin ? `<div class="checkin-pin">
      <span>Check-in PIN — show this at the counter</span>
      <strong>${esc(r.checkin_pin)}</strong>
      <small>Staff verify this PIN when you arrive${r.token_amount_paise ? `, then your ${money(r.token_amount_paise)} token is adjusted in the bill` : hasFoodPayment(r) ? " — your food payment has confirmed the seat, with no table charge" : ""}. Keep it private — anyone with the PIN can claim the table. It works only once.</small>
    </div>` : `<p class="muted">Show the reference at the door. We will keep your corner.</p>`}
    ${refundCopy ? `<p class="refund-copy">${esc(refundCopy)}</p>` : ""}
    <div class="confirmation-actions">
      <button class="btn ghost small" type="button" id="cancelBookingBtn">Cancel booking</button>
      <button class="btn small" type="button" id="bookAnotherBtn">Book another</button>
    </div>
    <p class="form-msg" id="confirmationMsg"></p>`;
  card.classList.remove("hidden");
  $("#bookAnotherBtn").addEventListener("click", () => {
    card.classList.add("hidden");
    $("#reserveForm").scrollIntoView({ behavior: "smooth" });
  });
  $("#cancelBookingBtn").addEventListener("click", (ev) => {
    const btn = ev.currentTarget;
    if (btn.dataset.armed !== "1") {
      btn.dataset.armed = "1";
      btn.textContent = hasFoodPayment(r)
        ? "Tap again to cancel — food payment is non-refundable"
        : "Tap again to confirm cancel";
      setTimeout(() => { btn.dataset.armed = ""; btn.textContent = "Cancel booking"; }, 4000);
      return;
    }
    btn.disabled = true; btn.textContent = "Cancelling…";
    post(`/api/auth/customer/reservations/${r.id}/cancel`).then(() => {
      const cancelCopy = [
        hasFoodPayment(r) ? "Food payment is non-refundable, so the food payment is not refunded." : "",
        r.token_amount_paise ? TOKEN_REFUND_COPY : "",
      ].filter(Boolean).join(" ") || "No charge was made for this booking.";
      card.innerHTML = `<p class="eyebrow">Booking cancelled</p>
        <h3>${esc(r.confirmation_code)} cancelled</h3>
        <p class="muted">${esc(cancelCopy)}</p>
        <button class="btn small" type="button" id="bookAnotherBtn2">Book another</button>`;
      $("#bookAnotherBtn2").addEventListener("click", () => {
        card.classList.add("hidden");
        $("#reserveForm").scrollIntoView({ behavior: "smooth" });
      });
      loadAvailability(r.date);
      if (currentCustomer) renderAccount().catch(() => {});
    }).catch((err) => {
      btn.disabled = false; btn.dataset.armed = ""; btn.textContent = "Cancel booking";
      msg($("#confirmationMsg"), err.message, false);
    });
  });
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/* ------------------------------------------------------------ forms */
const reserveFormRenderedAt = Date.now();
$("#addFoodToggle").addEventListener("change", (e) => {
  $("#preorderPanel").classList.toggle("hidden", !e.target.checked);
  if (e.target.checked) { updateWelcomeHints(); loadPreorderMenu(); }
  updatePreorderSummary();
});
$("#preorderCouponApply").addEventListener("click", applyPreorderCoupon);
$("#preorderCouponRemove").addEventListener("click", removePreorderCoupon);
$("#preorderCoupon").addEventListener("input", syncPreorderCouponButtons);
$("#preorderCoupon").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); applyPreorderCoupon(); }
});
document.querySelector('#reserveForm input[name="party_size"]')
  .addEventListener("input", updatePreorderSummary);

/* Merge a pay response (reservation fields, possibly nested, plus the
   pre-order summary) over the hold + form values for the confirmation card. */
function normalizeConfirmed(resp, hold, f) {
  const base = (resp && resp.reservation) || resp || {};
  return { ...f, ...hold, ...base,
    id: base.id ?? base.reservation_id ?? hold.reservation_id ?? hold.id,
    date: base.date || f.date, time: base.time || f.time,
    party_size: base.party_size ?? f.party_size,
    confirmation_code: base.confirmation_code || hold.confirmation_code,
    token_amount_paise: base.token_amount_paise ?? hold.token_amount_paise,
    _hasFood: !!(hold._hasFood || base._hasFood),
    food: base.food || hold.food,
    preorder: resp.preorder || resp.preorder_order || base.preorder || base.preorder_order || hold.preorder,
    amount_payable_paise: hold.amount_payable_paise,
    amount_paid_paise: resp.amount_paid_paise ?? base.amount_paid_paise
      ?? hold.amount_payable_paise };
}
$("#reserveForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const seatPreference = f.seat_preference; delete f.seat_preference;
  f.table_code = selectedTable.id;
  f.party_size = Number(f.party_size);
  f.form_started_at = reserveFormRenderedAt;
  if (!currentCustomer) {
    msg($("#reserveMsg"), "Sign in with your phone first — it takes 20 seconds and confirms your booking.", false);
    openAccount("reserve");
    return;
  }
  const todayIst = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const addFood = $("#addFoodToggle").checked;
  const lines = addFood ? preorderLines() : [];
  if (addFood && !lines.length) {
    /* Ticked "add food" but picked nothing: never fall through to a
       table-only token charge the guest did not ask for. */
    msg($("#reserveMsg"), "Add at least one item to pre-order, or untick “Add food”.", false);
    return;
  }
  const submitBtn0 = $("#reserveSubmit");
  submitBtn0.disabled = true; submitBtn0.textContent = "Holding your seat…";
  try {
    /* Seat first: the seat is held for 10 minutes while the guest pays;
       expiry releases it. Table + food (any date): food subtotal − one
       coupon + GST, no table token — the food payment confirms the seat.
       Future table-only: token checkout. Same-day table-only: free flow.
       Server amount_payable is the final truth before payment. */
    const viaCheckout = lines.length > 0 || f.date > todayIst;
    let r;
    if (viaCheckout) {
      const hold = await post("/api/checkout/reservation", {
        name: f.name, phone: f.phone, date: f.date, time: f.time,
        party_size: f.party_size, table_code: f.table_code,
        items: lines.map((l) => ({ menu_item_id: l.item.id, qty: l.qty })),
        coupon_code: lines.length && appliedCoupon ? appliedCoupon : undefined,
        idempotency_key: crypto.randomUUID ? crypto.randomUUID()
          : "res-" + Date.now() + "-" + Math.random().toString(16).slice(2),
        form_started_at: f.form_started_at,
      });
      r = { ...f, ...hold, id: hold.reservation_id, _hasFood: lines.length > 0 };
    } else {
      r = await post("/api/reservations", f);
    }
    if (!viaCheckout && f.date > todayIst && !r.token_required && r.status === "confirmed") {
      msg($("#reserveMsg"), "Something went wrong: future table-only bookings need a token. Please retry.", false);
      submitBtn0.disabled = false; updatePreorderSummary();
      return;
    }
    if ((r.token_required || r.payment_required)
        && (r.amount_payable_paise ?? r.token_amount_paise) > 0) {
      const payable = r.amount_payable_paise ?? r.token_amount_paise;
      const payLabel = `Pay ${money(payable)}${r.mock_payment === false ? "" : " (demo payment)"}`;
      const payPath = r.checkout_id
        ? `/api/checkout/${r.checkout_id}/pay`
        : `/api/reservations/${r.id}/pay-token`;
      msg($("#reserveMsg"), "", true);
      document.querySelector(".token-step")?.remove();
      const step = document.createElement("div");
      step.className = "token-step";
      step.innerHTML = '<p class="hold-countdown" data-hold-countdown role="timer">Seat held for 10:00 — expiry releases the seat</p>';
      const payBtn = document.createElement("button");
      payBtn.type = "button"; payBtn.className = "btn"; payBtn.id = "payTokenBtn";
      payBtn.textContent = payLabel;
      step.appendChild(payBtn);
      const submitBtn = $("#reserveForm button[type=submit]");
      submitBtn.disabled = true; submitBtn.style.display = "none";
      showPendingCard(r, seatPreference);
      $("#confirmationCard").after(step);
      $("#confirmationCard").scrollIntoView({ behavior: "smooth", block: "start" });
      const restoreSubmit = () => {
        submitBtn.disabled = false; submitBtn.style.display = "";
        updatePreorderSummary();
      };
      const outcome = await new Promise((resolve) => {
        const stopCountdown = startHoldCountdown(r, () => {
          step.remove(); restoreSubmit();
          showExpiredCard(r);
          loadAvailability(f.date);
          resolve("expired");
        });
        payBtn.addEventListener("click", async () => {
          payBtn.disabled = true; payBtn.textContent = "Paying…";
          try {
            const created = await post(payPath, { action: "create_order" });
            if (created.mock) {
              r = normalizeConfirmed(await post(payPath, { method: "mock" }), r, f);
            } else {
              await loadRazorpayCheckout(created, async (resp) => {
                r = normalizeConfirmed(await post(payPath, resp), r, f);
              }, lines.length ? "Pre-order food at Brew & Bean — no table charge, food payment confirms the seat" : undefined);
            }
            stopCountdown(); step.remove(); restoreSubmit();
            resolve("paid");
          } catch (err) {
            if (/expired|book again/i.test(err.message)) {
              stopCountdown(); step.remove(); restoreSubmit();
              showExpiredCard(r); loadAvailability(f.date); resolve("expired"); return;
            }
            msg($("#reserveMsg"), err.message, false); payBtn.disabled = false;
            payBtn.textContent = payLabel; }
        });
      });
      if (outcome === "expired") return;
    } else if (viaCheckout) {
      r = normalizeConfirmed(r, r, f);
    }
    msg($("#reserveMsg"), "", true);
    submitBtn0.disabled = false;
    showConfirmation(r, seatPreference);
    loadAvailability(f.date, { clearSelection: true, bookedTime: r.time });
    if (viaCheckout) {
      /* Clear the pre-order so a second booking starts clean; the welcome
         coupon may now be used, so refresh the account state. */
      preorderCart.clear(); appliedCoupon = "";
      preorderPreview = null; preorderPreviewKey = "";
      $("#preorderCoupon").value = "";
      $("#addFoodToggle").checked = false;
      $("#preorderPanel").classList.add("hidden");
      if (preorderMenu) renderPreorderMenu();
      refreshCustomer();
    }
    updatePreorderSummary();
  } catch (err) {
    submitBtn0.disabled = false; updatePreorderSummary();
    msg($("#reserveMsg"), err.message, false);
  }
});
$("#feedbackForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.rating = Number(f.rating);
  try { await post("/api/feedback", f); toast("Feedback sent to the owner"); msg($("#feedbackMsg"), "Thank you! Your feedback reached the owner.", true); e.target.reset(); }
  catch (err) { msg($("#feedbackMsg"), err.message, false); }
});
$("#redeemForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/redeem", f);
    toast("Coupon redeemed"); msg($("#redeemMsg"), `Redeemed: ${r.discount_percent}% off (${r.title}). Show this at billing.`, true);
  } catch (err) { msg($("#redeemMsg"), err.message, false); }
});

/* ------------------------------------------------------------ chat */
$("#chatToggle").addEventListener("click", () => {
  const box = $("#chatBox"); box.classList.toggle("hidden");
  $("#chatToggle").setAttribute("aria-expanded", String(!box.classList.contains("hidden")));
});
async function sendChat(text) {
  if (!text) return;
  $("#chatLog").innerHTML += `<p class="me">${esc(text)}</p>`;
  $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
  try {
    const r = await post("/api/chat", { message: text });
    $("#chatLog").innerHTML += `<p class="bot">${esc(r.reply)}</p>`;
  } catch { $("#chatLog").innerHTML += `<p class="bot">Sorry, I could not reply just now.</p>`; }
  $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
}
$("#chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = e.target.message; const text = input.value.trim(); input.value = "";
  sendChat(text);
});
document.querySelectorAll("[data-chat]").forEach((b) =>
  b.addEventListener("click", () => sendChat(b.dataset.chat)));

/* ------------------------------------------------------------ interactions */
document.querySelectorAll(".menu-tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".menu-tab").forEach((x) => x.classList.toggle("active", x === b));
  const rail = $("#menuRail");
  if (b.dataset.filter === "All") { rail.scrollTo({ left: 0, behavior: "smooth" }); return; }
  const chapter = rail.querySelector(`[data-chapter="${CSS.escape(b.dataset.filter)}"]`);
  if (chapter) rail.scrollTo({ left: chapter.offsetLeft - rail.offsetLeft - 24, behavior: "smooth" });
}));
$("#listToggle").addEventListener("click", () => { renderList(); $("#listDrawer").classList.remove("hidden"); });
$("#listClose").addEventListener("click", () => $("#listDrawer").classList.add("hidden"));
$("#listReserve").addEventListener("click", () => $("#listDrawer").classList.add("hidden"));

function paintStars(value) {
  document.querySelectorAll(".star").forEach((st) =>
    st.classList.toggle("on", Number(st.dataset.value) <= value));
}
document.querySelectorAll(".star").forEach((st) => {
  st.addEventListener("click", () => { $("#ratingInput").value = st.dataset.value; paintStars(Number(st.dataset.value)); });
  st.addEventListener("mouseenter", () => paintStars(Number(st.dataset.value)));
});
document.querySelector(".stars").addEventListener("mouseleave", () => paintStars(Number($("#ratingInput").value)));
paintStars(5);
$("#feedbackForm").addEventListener("reset", () => setTimeout(() => { $("#ratingInput").value = 5; paintStars(5); }, 0));

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const revealObserver = new IntersectionObserver((entries) => {
  entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); revealObserver.unobserve(e.target); } });
}, { threshold: 0.1 });
document.querySelectorAll(".reveal").forEach((el) => revealObserver.observe(el));
/* Safety net: never leave content invisible if IO misses (anchor jumps etc.) */
function revealInView() {
  document.querySelectorAll(".reveal:not(.in)").forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.top < window.innerHeight * 0.92 && r.bottom > 0) el.classList.add("in");
  });
}
window.addEventListener("scroll", revealInView, { passive: true });
window.addEventListener("load", revealInView);
setTimeout(revealInView, 600);

let ticking = false;
window.addEventListener("scroll", () => {
  if (ticking) return; ticking = true;
  requestAnimationFrame(() => {
    const y = window.scrollY;
    const track = $("#portalTrack");
    const heroEnd = document.body.classList.contains("portal-on") && track
      ? track.offsetHeight - window.innerHeight * 0.92
      : window.innerHeight * 0.72;
    $("#topbar").classList.toggle("solid", y > heroEnd);
    ticking = false;
  });
}, { passive: true });

/* Taj portal-zoom hero: scroll scrubs the blue-hour cafe -> arch -> Taj
   video; headline/CTA fade as you pass through. Poster paints first;
   the base64 video asset lazy-loads after window load and decodes to a
   Blob (snapshot pushes are UTF-8-only, so no binary file). At the top
   it autoplays muted once as an attract loop; first scroll hands
   control to the scrub. Reduced-motion / data-saver / 2G keep the
   static poster hero at normal height. */
(function initPortal() {
  const track = $("#portalTrack");
  const video = $("#portalVideo");
  if (!track || !video) return;
  const conn = navigator.connection || {};
  const saveData = conn.saveData || /(^|-)2g$/.test(conn.effectiveType || "");
  const stickyOk = window.CSS && CSS.supports("overflow", "clip");
  if (reducedMotion || saveData || !stickyOk) { video.remove(); return; }
  document.body.classList.add("portal-on");
  const inner = track.querySelector(".hero-inner");
  const cue = track.querySelector(".scroll-cue");
  const caption = $("#portalCaption");
  let target = 0, progress = 0, ready = false, auto = true, raf = null;
  const clamp01 = (v) => Math.min(1, Math.max(0, v));
  function measure() {
    const total = track.offsetHeight - window.innerHeight;
    target = total > 0 ? clamp01(-track.getBoundingClientRect().top / total) : 0;
    if (window.scrollY > 8 && auto) { auto = false; video.pause(); }
  }
  function apply() {
    track.style.setProperty("--portal-p", progress.toFixed(4));
    const copy = 1 - clamp01(progress / 0.45);
    if (inner) {
      inner.style.opacity = copy.toFixed(3);
      inner.style.transform = `translateY(${(-46 * progress).toFixed(1)}px)`;
    }
    if (cue) cue.style.opacity = (1 - clamp01(progress / 0.18)).toFixed(3);
    document.body.classList.toggle("portal-copy-gone", progress > 0.35);
    if (caption) {
      const show = clamp01((progress - 0.55) / 0.25) * (1 - clamp01((progress - 0.96) / 0.04));
      caption.style.opacity = show.toFixed(3);
    }
    if (ready && !auto && video.duration) {
      const want = progress * (video.duration - 0.05);
      if (Math.abs(video.currentTime - want) > 0.04) {
        try { video.currentTime = want; } catch (e) {}
      }
    }
  }
  function frame() {
    progress += (target - progress) * 0.14;
    if (Math.abs(target - progress) < 0.0005) progress = target;
    apply();
    raf = (Math.abs(target - progress) > 0.0005 ||
           track.getBoundingClientRect().bottom > 0)
      ? requestAnimationFrame(frame) : null;
  }
  function kick() { measure(); if (!raf) raf = requestAnimationFrame(frame); }
  window.addEventListener("scroll", kick, { passive: true });
  window.addEventListener("resize", kick);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) video.pause();
  });
  kick();
  function loadVideo() {
    const s = document.createElement("script");
    s.src = "/portal-video.js";
    s.onload = () => {
      try {
        const b64 = window.CAFEFLOW_PORTAL_VIDEO_B64 || "";
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        video.src = URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
        video.addEventListener("canplay", () => {
          ready = true;
          document.body.classList.add("portal-video-ready");
          if (auto && window.scrollY <= 8) {
            video.play().catch(() => {});
          } else { kick(); }
        }, { once: true });
      } catch (e) { /* poster hero remains */ }
    };
    document.head.appendChild(s);
  }
  if (document.readyState === "complete") loadVideo();
  else window.addEventListener("load", loadVideo, { once: true });
})();

function makeDraggable(el) {
  if (!el) return;
  let drag = null;
  el.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button,a")) return;
    drag = { x: e.clientX, left: el.scrollLeft, moved: false };
  });
  window.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    if (Math.abs(dx) > 4) { drag.moved = true; el.classList.add("dragging"); }
    el.scrollLeft = drag.left - dx;
  });
  window.addEventListener("pointerup", () => { drag = null; el.classList.remove("dragging"); });
}
makeDraggable($("#galleryStrip"));
makeDraggable($("#menuRail"));
$("#menuRail").addEventListener("scroll", updateRailProgress, { passive: true });
window.addEventListener("resize", updateRailProgress);

/* Theme */
function syncThemeButton() {
  const dark = document.documentElement.dataset.theme === "dark";
  const b = $("#themeToggle"); if (!b) return;
  b.setAttribute("aria-pressed", String(dark));
  b.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}
$("#themeToggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("cafeflow-theme", next); } catch (e) {}
  syncThemeButton();
  toast(next === "dark" ? "Night mode — lamps on" : "Daylight mode — window light");
});
syncThemeButton();

/* Hero mood line + open-now */
(function initMood() {
  const h = istNowMinutes() / 60; // cafe time (IST), not visitor timezone
  const moods = [
    [10, 13, "Morning · window light and first bakes"],
    [13, 17, "Afternoon · study light, plug points free"],
    [17, 20.5, "Evening · golden hour, corner tables first"],
    [20.5, 23, "Night · lamps on, low voices"],
  ];
  const mood = moods.find(([a, b]) => h >= a && h < b);
  if (mood) $("#heroEyebrow").textContent = `Fatehabad Road · Tajganj, Agra — ${mood[2]}`;
  const open = h >= 10 && h < 23;
  $("#pulseOpen").textContent = open ? "Open now · closes 11 PM" : "Closed · opens 10 AM";
  $("#openDot").classList.toggle("closed", !open);
})();

/* Boot */
const _shot = new URLSearchParams(location.search);
if (_shot.has('shot')) { document.body.classList.add('shot');
  const y = Number(_shot.get('y') || 0);
  if (y) setTimeout(() => window.scrollTo(0, y), 350); }
selectTable("W2", false);
bindAddButtons();
// Bind date handling immediately: if the user picks a future date while
// /api/cafe is still loading (cold start), policy note + slots must react
// and loadCafe must not reset their choice back to today.
(() => {
  const di = document.querySelector('#reserveForm input[name="date"]');
  if (di && !di.dataset.bound) { di.dataset.bound = "1";
    const onDate = () => { updatePolicyNote(); if (di.value) loadAvailability(di.value); };
    di.addEventListener("change", onDate);
    di.addEventListener("input", onDate); }
})();
loadCafe();

/* ---------------------------------------------------- customer auth */
let currentCustomer = null;
let authPhone = "";

function syncAuthUi() {
  $("#signInToggle").textContent = currentCustomer
    ? `Hi, ${currentCustomer.name.split(" ")[0]}` : "Sign in";
  const navSignIn = $("#navSignIn");
  if (navSignIn) navSignIn.textContent = currentCustomer
    ? "Hi, " + currentCustomer.name.split(" ")[0] : "Sign in";
  const note = $("#reserveAuthNote");
  if (note) note.textContent = currentCustomer
    ? `Signed in as ${currentCustomer.name} (${currentCustomer.phone}).`
    : "Sign in with your phone to book — it keeps prank bookings out.";
  if (currentCustomer) {
    const form = $("#reserveForm");
    if (form) {
      form.elements.name.value = currentCustomer.name;
      form.elements.phone.value = currentCustomer.phone;
    }
  }
  updateWelcomeHints();
  updatePreorderSummary();
}

async function refreshCustomer() {
  try {
    currentCustomer = (await api("/api/auth/customer/me")).customer;
  } catch { currentCustomer = null; }
  syncAuthUi();
  return currentCustomer;
}

function openAccount(reason) {
  $("#accountDrawer").classList.remove("hidden");
  if (currentCustomer) renderAccount();
  else renderSignIn(reason);
}
$("#signInToggle").addEventListener("click", () => openAccount());
$("#accountClose").addEventListener("click", () =>
  $("#accountDrawer").classList.add("hidden"));

function renderSignIn(reason) {
  $("#accountTitle").textContent = "Sign in";
  $("#accountBody").innerHTML = `
    <p class="muted">${reason === "reserve"
      ? "One quick code and your table is booked — no password to remember."
      : "Your phone is your account: reservations, orders and your usual, remembered."}</p>
    <form id="codeForm">
      <label>Phone <input name="phone" inputmode="tel" autocomplete="tel" required placeholder="98765 43210"></label>
      <button class="btn wide" type="submit">Send code on WhatsApp</button>
      <p class="form-msg" id="codeMsg"></p>
    </form>
    <div id="verifyBox"></div>`;
  $("#codeForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    authPhone = new FormData(e.target).get("phone").trim();
    try {
      const r = await post("/api/auth/customer/request-code", { phone: authPhone });
      renderVerify(r);
    } catch (err) { msg($("#codeMsg"), err.message, false); }
  });
}

function renderVerify(r) {
  $("#verifyBox").innerHTML = `
    ${r.demo_code ? `<div class="demo-code">Demo mode — WhatsApp is mocked, so your code is
      <strong>${esc(r.demo_code)}</strong><br><small>In production this only arrives on your phone.</small></div>` : ""}
    <form id="verifyForm">
      <label>6-digit code <input name="code" inputmode="numeric" autocomplete="one-time-code"
        required maxlength="6" placeholder="••••••" style="letter-spacing:.3em"></label>
      <label>Your name <input name="name" autocomplete="name" placeholder="For your table and usual order"></label>
      <button class="btn wide" type="submit">Verify &amp; sign in</button>
      <p class="form-msg" id="verifyMsg"></p>
    </form>`;
  $("#verifyForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    try {
      const v = await post("/api/auth/customer/verify",
        { phone: authPhone, code: f.code, name: f.name });
      currentCustomer = v.customer;
      syncAuthUi();
      toast(`Welcome${v.customer.returning ? " back" : ""}, ${v.customer.name.split(" ")[0]}`);
      renderAccount();
    } catch (err) { msg($("#verifyMsg"), err.message, false); }
  });
}

async function renderAccount() {
  /* Fresh profile so the welcome coupon status is current. */
  try {
    const fresh = (await api("/api/auth/customer/me")).customer;
    if (fresh) { currentCustomer = fresh; syncAuthUi(); }
  } catch { /* keep the profile we have */ }
  const c = currentCustomer;
  if (!c) { renderSignIn(); return; }
  const w = c.welcome_coupon;
  const welcomeHtml = w && w.code ? `
    <div class="account-sec welcome-coupon">
      <h3>Your welcome coupon</h3>
      <div class="welcome-code-row">
        <span class="welcome-code">${esc(w.code)}</span>
        ${welcomeUsable(w) ? `<button type="button" class="btn ghost small" id="copyWelcome">Copy</button>` : ""}
      </div>
      <p class="muted">${esc(welcomeTerms(w))} on one order — ${
        welcomeUsable(w) ? "ready to use at reservation checkout or table ordering."
        : /expired/i.test(String(w.status || "")) ? "this one has expired."
        : "already used. Thank you for coming in."}</p>
      ${welcomeUsable(w) ? `<button type="button" class="btn small" id="useWelcomeInReserve">Use it with a reservation</button>` : ""}
    </div>` : "";
  $("#accountTitle").textContent = `Hi, ${c.name.split(" ")[0]}`;
  $("#accountBody").innerHTML = `
    <p class="muted">${esc(c.phone)} · ${c.visit_count} visits${c.usual_item
      ? ` · usual: <strong>${esc(c.usual_item)}</strong>` : ""}</p>
    ${welcomeHtml}
    <div class="account-sec"><h3>My reservations</h3>
      <p class="muted small">Food payment is non-refundable, including on cancellation. A token refund (cancel at least 2 hours before) applies to the token only — tokens are for future table-only bookings.</p>
      <div id="myRes"><p class="muted">Loading…</p></div></div>
    <div class="account-sec"><h3>My table orders</h3><div id="myOrders"><p class="muted">Loading…</p></div></div>
    <div class="account-sec">
      <label style="display:flex;gap:.6rem;align-items:flex-start;font-weight:500">
        <input type="checkbox" id="consentToggle" ${c.consent_marketing ? "checked" : ""}
               style="width:auto;margin-top:.25rem">
        <span>WhatsApp me an offer when I have not visited in a while</span>
      </label>
      <button class="btn ghost wide" type="button" id="logoutBtn">Sign out</button>
    </div>`;
  const copyWelcome = $("#copyWelcome");
  if (copyWelcome) copyWelcome.addEventListener("click", () => copyCode(w.code));
  const useWelcome = $("#useWelcomeInReserve");
  if (useWelcome) useWelcome.addEventListener("click", () => {
    $("#accountDrawer").classList.add("hidden");
    const toggle = $("#addFoodToggle");
    if (!toggle.checked) { toggle.checked = true; toggle.dispatchEvent(new Event("change")); }
    $("#preorderCoupon").value = w.code;
    applyPreorderCoupon();
    $("#reserve").scrollIntoView({ behavior: "smooth" });
  });
  $("#consentToggle").addEventListener("change", async (e) => {
    const r = await post("/api/auth/customer/consent", { consent: e.target.checked });
    currentCustomer = r.customer;
    toast(e.target.checked ? "Offers on — see you soon" : "Offers off");
  });
  $("#logoutBtn").addEventListener("click", async () => {
    await post("/api/auth/customer/logout");
    currentCustomer = null;
    syncAuthUi();
    $("#accountDrawer").classList.add("hidden");
    toast("Signed out");
  });
  try {
    const { reservations } = await api("/api/auth/customer/reservations");
    $("#myRes").innerHTML = reservations.length ? reservations.map((r) => `
      <div class="account-row"><span><strong>${esc(humanDate(r.date))} · ${esc(r.time)}</strong>
        <small>${r.party_size} guests · ${esc(r.status)} · ${esc(r.confirmation_code)}${r.token_amount_paise ? ` · token ₹${r.token_amount_paise/100} ${esc(r.token_status)}` : ""}</small></span>
        ${["confirmed", "hold"].includes(r.status)
          ? `<button class="btn ghost small" type="button" data-cancel-res="${r.id}">Cancel</button>` : ""}
      </div>`).join("")
      : '<p class="muted">No reservations yet. <a href="#reserve" id="acctReserve">Book your corner</a>.</p>';
    document.querySelectorAll("[data-cancel-res]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (b.dataset.armed !== "1") {
          b.dataset.armed = "1"; b.textContent = "Tap again to cancel";
          setTimeout(() => { b.dataset.armed = ""; b.textContent = "Cancel"; }, 4000);
          return;
        }
        await post(`/api/auth/customer/reservations/${b.dataset.cancelRes}/cancel`);
        toast("Reservation cancelled — food payment is non-refundable");
        renderAccount();
      }));
    const link = $("#acctReserve");
    if (link) link.addEventListener("click", () =>
      $("#accountDrawer").classList.add("hidden"));
  } catch (e) { $("#myRes").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  try {
    const { orders } = await api("/api/auth/customer/orders");
    $("#myOrders").innerHTML = orders.length ? orders.map((o) => `
      <div class="account-row"><span><strong>Table ${esc(o.table_label)} · #${o.id}</strong>
        <small>${o.items.map((i) => `${i.qty}× ${esc(i.name)}`).join(", ")}</small></span>
        <span>₹${(o.total_paise / 100).toLocaleString("en-IN")}<br>
        <small>${esc(o.status)} · ${esc(o.payment_status)}</small></span></div>`).join("")
      : '<p class="muted">No table orders yet. Scan the QR on your table, or try <a href="/order">demo ordering</a>.</p>';
  } catch (e) { $("#myOrders").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}

refreshCustomer();

/* B4 festival theme pack: CSS vars + greeting + subtle canvas effect.
   Reduced-motion safe; auto-reverts server-side after end date. */
(async () => {
  try {
    const { theme } = await api("/api/theme");
    if (!theme) return;
    const dark = document.documentElement.dataset.theme === "dark";
    const vars = dark && theme.vars_dark ? { ...theme.vars, ...theme.vars_dark } : theme.vars;
    Object.entries(vars || {}).forEach(([k, v]) =>
      document.documentElement.style.setProperty(k, v));
    const g = $("#themeGreeting");
    if (g) {
      g.textContent = theme.greeting +
        (theme.terms
          ? ` · ${theme.terms} with code ${theme.coupon_code}`
          : theme.discount_percent
            ? ` · ${theme.discount_percent}% off with code ${theme.coupon_code}` : "");
      g.classList.remove("hidden");
    }
    const spot = $("#themeSpotlight");
    if (spot && theme.spotlight_dish) {
      const d = theme.spotlight_dish;
      spot.innerHTML = `${d.img ? `<img src="${esc(photoFor(d.img))}" alt="${esc(d.name)}">` : ""}
        <div><div class="spot-name">${esc(theme.label)} spotlight · ${esc(d.name)}</div>
        <div class="spot-price">${d.offer_price_paise ? `<span class="price-strike">₹${d.original_price_rupees}</span>` : ""}₹${d.price_rupees}
        · <a href="#reserve">Reserve &amp; pre-order</a></div></div>`;
      spot.classList.remove("hidden");
    }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const canvas = $("#themeEffect");
    if (!canvas || !theme.effect) return;
    const ctx = canvas.getContext("2d");
    const resize = () => { canvas.width = canvas.offsetWidth; canvas.height = canvas.offsetHeight; };
    resize(); window.addEventListener("resize", resize);
    const N = theme.effect === "rain" ? 90 : 55;
    const parts = Array.from({ length: N }, () => ({
      x: Math.random(), y: Math.random(),
      r: 1 + Math.random() * 2.4, s: .0006 + Math.random() * .0016,
      drift: (Math.random() - .5) * .0006,
    }));
    const colors = { snowfall: "rgba(255,255,255,.85)",
                     petals: "rgba(243,198,198,.8)",
                     rain: "rgba(190,215,230,.55)" };
    (function tick() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = colors[theme.effect] || colors.petals;
      parts.forEach((p) => {
        p.y += p.s; p.x += p.drift;
        if (p.y > 1) { p.y = -0.02; p.x = Math.random(); }
        ctx.beginPath();
        ctx.arc(p.x * canvas.width, p.y * canvas.height, p.r, 0, Math.PI * 2);
        ctx.fill();
      });
      requestAnimationFrame(tick);
    })();
  } catch { /* no theme: normal site */ }
})();

/* Reviewer fixes: mobile nav drawer, sticky suppression, floor zoom */
(function initNavDrawer() {
  const drawer = $("#navDrawer"), toggle = $("#navToggle");
  if (!drawer || !toggle) return;
  const open = () => { drawer.classList.remove("hidden");
    toggle.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-label", "Close menu"); $("#navClose").focus(); };
  const close = () => { drawer.classList.add("hidden");
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "Open menu"); toggle.focus(); };
  toggle.addEventListener("click", () =>
    drawer.classList.contains("hidden") ? open() : close());
  $("#navClose").addEventListener("click", close);
  drawer.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => {
    drawer.classList.add("hidden"); toggle.setAttribute("aria-expanded", "false"); }));
  $("#navSignIn").addEventListener("click", () => { close(); openAccount(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !drawer.classList.contains("hidden")) close(); });
})();
(function initStickySuppression() {
  const btn = $("#stickyReserve"); if (!btn) return;
  const visible = new Set();
  const io = new IntersectionObserver((entries) => {
    entries.forEach((e) => e.isIntersecting
      ? visible.add(e.target.id) : visible.delete(e.target.id));
    btn.classList.toggle("suppressed", visible.size > 0);
  }, { threshold: 0.12 });
  ["floor", "reserve"].forEach((id) => { const el = document.getElementById(id);
    if (el) io.observe(el); });
  // Hide while scrolling down (reading), reveal on scroll up.
  let lastY = window.scrollY;
  window.addEventListener("scroll", () => {
    const y = window.scrollY, dy = y - lastY;
    if (Math.abs(dy) > 8) {
      btn.classList.toggle("scroll-hidden", dy > 0 && y > 400);
      lastY = y;
    }
  }, { passive: true });
})();
(function initFloorZoom() {
  const svg = $("#floorPlan"), wrap = document.querySelector(".floor-wrap"),
        view = $("#floorViewport"), hint = $("#floorHint");
  if (!svg || !wrap || !view) return;
  let scale = 1, dragged = false;
  const apply = () => { svg.style.width = (scale * 100) + "%"; svg.style.maxWidth = "none";
    if (hint) hint.classList.toggle("hidden", !(scale > 1 && !dragged)); };
  $("#floorZoomIn").addEventListener("click", () => { scale = Math.min(2.6, scale + 0.4); apply(); });
  $("#floorZoomOut").addEventListener("click", () => { scale = Math.max(1, scale - 0.4); apply(); });
  const expandBtn = $("#floorExpand");
  expandBtn.addEventListener("click", () => {
    const on = wrap.classList.toggle("expanded");
    expandBtn.textContent = on ? "Close" : "Expand";
    expandBtn.setAttribute("aria-label", on ? "Close expanded floor plan" : "Expand floor plan");
    if (on) { scale = 1; apply(); view.scrollLeft = 0; view.scrollTop = 0; }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && wrap.classList.contains("expanded")) expandBtn.click(); });
  // drag-to-pan (mouse + touch via pointer events); native scroll still works
  let pan = null;
  view.addEventListener("pointerdown", (e) => {
    if (scale <= 1) return;
    pan = { x: e.clientX, y: e.clientY, sl: view.scrollLeft, st: view.scrollTop, moved: false };
  });
  view.addEventListener("pointermove", (e) => {
    if (!pan) return;
    const dx = e.clientX - pan.x, dy = e.clientY - pan.y;
    if (Math.abs(dx) + Math.abs(dy) > 6) { pan.moved = true; dragged = true;
      if (hint) hint.classList.add("hidden"); }
    view.scrollLeft = Math.max(0, Math.min(view.scrollWidth - view.clientWidth, pan.sl - dx));
    view.scrollTop = Math.max(0, Math.min(view.scrollHeight - view.clientHeight, pan.st - dy));
  });
  ["pointerup","pointercancel","pointerleave"].forEach((ev) =>
    view.addEventListener(ev, () => { pan = null; }));
  view.addEventListener("click", (e) => { if (dragged && pan === null) {
    // suppress table click right after a pan drag
    if (view.dataset.justDragged) { e.stopPropagation(); e.preventDefault();
      delete view.dataset.justDragged; } } }, true);
  view.addEventListener("pointerup", () => { if (dragged) {
    view.dataset.justDragged = "1"; setTimeout(() => delete view.dataset.justDragged, 250); } });
  apply();
})();

/* AI-designed live banner (owner prompt -> published template). Rendered
   as an SVG data-URI image so owner text cannot inject markup. */
(async () => {
  try {
    const { banner } = await api("/api/banner");
    const box = $("#liveBanner");
    if (!banner || !box) return;
    box.innerHTML = `<img class="banner-svg" alt="${esc(banner.headline)}" src="${esc(banner.svg_url)}" loading="lazy">
      <p class="muted small">${esc(banner.image_label || "")} · valid till ${esc(humanDate(banner.ends_on))}</p>`;
    box.classList.remove("hidden");
  } catch { /* no live banner */ }
})();
