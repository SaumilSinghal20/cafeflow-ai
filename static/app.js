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
    const items = MENU.filter((m) => m.category === ch.category);
    if (!items.length) return "";
    return `<article class="chapter" data-chapter="${esc(ch.category)}">
      <figure class="chapter-photo"><img src="${ch.img}" alt="${esc(ch.alt)}" loading="lazy">
        <figcaption>${esc(ch.caption)}</figcaption></figure>
      <div class="chapter-body">
        <p class="eyebrow">Chapter ${String(ci + 1).padStart(2, "0")}</p>
        <h3>${esc(ch.title)}</h3>
        <p class="chapter-intro">${esc(ch.intro)}</p>
        ${items.map((m) => `<div class="menu-row">
          <div><h4>${m.veg ? '<span class="veg-badge" title="Vegetarian" aria-label="Vegetarian"></span>' : ""}${esc(m.item)}${m.tag ? ` <span class="notes">· ${esc(m.tag)}</span>` : ""}</h4>
          <p>${esc(m.desc || "")}</p><p class="notes">${esc(menuNote(m))}</p></div>
          <span class="menu-price">₹${m.price}</span>${addButton(m.item)}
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
  renderMenu();
  renderOffers(data.offers);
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
function loadRazorpayCheckout(created, onPaid) {
  return new Promise((resolve, reject) => {
    const open = () => {
      const rz = new Razorpay({ key: created.key_id, amount: created.amount_paise,
        currency: "INR", order_id: created.razorpay_order_id, name: "Brew & Bean",
        description: "Reservation token (adjusted in bill)",
        handler: async (resp) => { try { await onPaid(resp); resolve(); } catch(e){ reject(e); } },
        modal: { ondismiss: () => reject(new Error("Payment cancelled — table still held for a few minutes.")) } });
      rz.open();
    };
    if (window.Razorpay) return open();
    const sc = document.createElement("script");
    sc.src = "https://checkout.razorpay.com/v1/checkout.js";
    sc.onload = open; sc.onerror = () => reject(new Error("Could not load payment page."));
    document.head.appendChild(sc);
  });
}
function updatePolicyNote() {
  const note = $("#reservePolicyNote"); if (!note) return;
  const dateInput = document.querySelector('#reserveForm input[name="date"]');
  const party = Number(document.querySelector('#reserveForm input[name="party_size"]')?.value || 2);
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const pol = window._bookingPolicy || { token_small_paise: 30000, token_large_paise: 50000 };
  if (!dateInput.value || dateInput.value <= today) {
    note.textContent = "Free booking for today — no token needed.";
  } else {
    const amt = (party <= 4 ? pol.token_small_paise : pol.token_large_paise) / 100;
    note.textContent = `₹${amt} token, adjusted in your bill. Free cancellation up to 2 hours before.`;
  }
}
function renderOffers(offers) {
  $("#offersGrid").innerHTML = offers.length ? offers.map((o) =>
    `<div class="offer-row"><h3>${esc(o.title)}</h3>
     <div class="offer-code"><span class="code">${esc(o.coupon_code)}</span>
     <button type="button" class="copy-btn" data-copy="${esc(o.coupon_code)}">Copy code</button></div>
     <small>Valid till ${esc(humanDate(o.ends_on))} · code set by the owner, never by the system</small></div>`).join("")
    : `<div class="offer-row"><h3>No live offers right now.</h3><small>The Spanish latte is still here.</small></div>`;
  document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast(`Code ${b.dataset.copy} copied`); }
    catch { toast(`Your code is ${b.dataset.copy}`); }
  }));
  $("#heroOffer").textContent = offers.length
    ? `${offers[0].title} — code ${offers[0].coupon_code} (till ${humanDate(offers[0].ends_on)})`
    : "Fresh coffee, warm croissants, quiet corners.";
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
    const text = "Held for " + Math.floor(left / 60) + ":" +
      String(left % 60).padStart(2, "0");
    document.querySelectorAll("[data-hold-countdown]").forEach((el) => {
      el.textContent = text;
    });
    if (left <= 0) { clearInterval(timer); onExpire(); }
  };
  const timer = setInterval(tick, 250);
  tick();
  return () => clearInterval(timer);
}
function showPendingCard(r, seatPreference) {
  const card = $("#confirmationCard"); if (!card) return;
  card.innerHTML = `
    <p class="eyebrow">Table held</p>
    <h3>${esc(seatPreference || ("Table " + (r.table_code || "")))}</h3>
    <div class="confirmation-facts">
      <div class="fact-full"><span>Date</span><strong>${esc(dateLabel(r.date))}</strong></div>
      <div><span>Time</span><strong>${esc(r.time)}</strong></div>
      <div><span>Guests</span><strong>${esc(r.party_size)}</strong></div>
      <div><span>Hold reference</span><strong>${esc(r.confirmation_code)}</strong></div>
      <div><span>Token</span><strong>₹${r.token_amount_paise/100} pending</strong></div>
    </div>
    <p class="not-confirmed">Not confirmed yet. Pay within the time shown to keep your table.</p>`;
  card.classList.remove("hidden");
}
function showExpiredCard(r) {
  const card = $("#confirmationCard"); if (!card) return;
  card.innerHTML = `
    <p class="eyebrow">Hold expired</p>
    <h3>Table released</h3>
    <p class="muted">The token was not paid in time, so ${esc(r.confirmation_code)} was released. No charge was made.</p>
    <button class="btn small" type="button" id="bookAgainBtn">Book again</button>`;
  card.classList.remove("hidden");
  $("#bookAgainBtn").addEventListener("click", () => {
    card.classList.add("hidden");
    $("#reserveForm").scrollIntoView({ behavior: "smooth" });
  });
}

function showConfirmation(r, seatPreference) {
  const card = $("#confirmationCard"); if (!card) return;
  const token = r.token_amount_paise
    ? `<div><span>Token</span><strong>₹${r.token_amount_paise/100} paid</strong></div>` : "";
  card.innerHTML = `
    <p class="eyebrow">Table reserved</p>
    <h3>${esc(seatPreference || ("Table " + (r.table_code || "")))}</h3>
    <div class="confirmation-facts">
      <div class="fact-full"><span>Date</span><strong>${esc(dateLabel(r.date))}</strong></div>
      <div><span>Time</span><strong>${esc(r.time)}</strong></div>
      <div><span>Guests</span><strong>${esc(r.party_size)}</strong></div>
      <div><span>Booking reference</span><strong>${esc(r.confirmation_code)}</strong></div>
      ${token}
    </div>
    ${r.checkin_pin ? `<div class="checkin-pin">
      <span>Check-in PIN — show this at the counter</span>
      <strong>${esc(r.checkin_pin)}</strong>
      <small>Staff verify this PIN when you arrive, then your ₹${r.token_amount_paise/100} token is deducted from the bill. Keep it private — anyone with the PIN can claim the table. It works only once.</small>
    </div>` : `<p class="muted">Show the reference at the door. We will keep your corner.</p>`}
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
      btn.dataset.armed = "1"; btn.textContent = "Tap again to confirm cancel";
      setTimeout(() => { btn.dataset.armed = ""; btn.textContent = "Cancel booking"; }, 4000);
      return;
    }
    btn.disabled = true; btn.textContent = "Cancelling…";
    post(`/api/auth/customer/reservations/${r.id}/cancel`).then(() => {
      card.innerHTML = `<p class="eyebrow">Booking cancelled</p>
        <h3>${esc(r.confirmation_code)} cancelled</h3>
        <p class="muted">${r.token_amount_paise ? "Token refund follows the cancellation policy." : "No charge — same-day booking was free."}</p>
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
  try {
    let r = await post("/api/reservations", f);
    const todayIst = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    if (f.date > todayIst && !r.token_required && r.status === "confirmed") {
      msg($("#reserveMsg"), "Something went wrong: future-date bookings need a token. Please retry.", false);
      return;
    }
    if (r.token_required) {
      const amt = r.token_amount_paise / 100;
      msg($("#reserveMsg"), "", true);
      document.querySelector(".token-step")?.remove();
      const step = document.createElement("div");
      step.className = "token-step";
      step.innerHTML = '<p class="hold-countdown" data-hold-countdown role="timer">Held for 10:00</p>';
      const payBtn = document.createElement("button");
      payBtn.type = "button"; payBtn.className = "btn"; payBtn.id = "payTokenBtn";
      payBtn.textContent = `Pay ₹${amt} token (demo payment)`;
      step.appendChild(payBtn);
      const submitBtn = $("#reserveForm button[type=submit]");
      submitBtn.disabled = true; submitBtn.style.display = "none";
      showPendingCard(r, seatPreference);
      $("#confirmationCard").after(step);
      $("#confirmationCard").scrollIntoView({ behavior: "smooth", block: "start" });
      const restoreSubmit = () => {
        submitBtn.disabled = false; submitBtn.style.display = "";
        submitBtn.textContent = "Confirm reservation";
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
            const created = await post(`/api/reservations/${r.id}/pay-token`, { action: "create_order" });
            if (created.mock) {
              r = await post(`/api/reservations/${r.id}/pay-token`, { method: "mock" });
            } else {
              await loadRazorpayCheckout(created, async (resp) => {
                r = await post(`/api/reservations/${r.id}/pay-token`, resp);
              });
            }
            stopCountdown(); step.remove(); restoreSubmit();
            resolve("paid");
          } catch (err) {
            if (/expired|book again/i.test(err.message)) {
              stopCountdown(); step.remove(); restoreSubmit();
              showExpiredCard(r); loadAvailability(f.date); resolve("expired"); return;
            }
            msg($("#reserveMsg"), err.message, false); payBtn.disabled = false;
            payBtn.textContent = `Pay ₹${amt} token (demo payment)`; }
        });
      });
      if (outcome === "expired") return;
    }
    msg($("#reserveMsg"), "", true);
    showConfirmation(r, seatPreference);
    loadAvailability(f.date, { clearSelection: true, bookedTime: r.time });
  } catch (err) { msg($("#reserveMsg"), err.message, false); }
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
    $("#topbar").classList.toggle("solid", y > window.innerHeight * 0.72);
    if (!reducedMotion && y < window.innerHeight * 1.2) {
      const img = $("#heroImg");
      if (img) img.style.translate = `0 ${(y * 0.22).toFixed(1)}px`;
    }
    ticking = false;
  });
}, { passive: true });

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
  const c = currentCustomer;
  $("#accountTitle").textContent = `Hi, ${c.name.split(" ")[0]}`;
  $("#accountBody").innerHTML = `
    <p class="muted">${esc(c.phone)} · ${c.visit_count} visits${c.usual_item
      ? ` · usual: <strong>${esc(c.usual_item)}</strong>` : ""}</p>
    <div class="account-sec"><h3>My reservations</h3><div id="myRes"><p class="muted">Loading…</p></div></div>
    <div class="account-sec"><h3>My table orders</h3><div id="myOrders"><p class="muted">Loading…</p></div></div>
    <div class="account-sec">
      <label style="display:flex;gap:.6rem;align-items:flex-start;font-weight:500">
        <input type="checkbox" id="consentToggle" ${c.consent_marketing ? "checked" : ""}
               style="width:auto;margin-top:.25rem">
        <span>WhatsApp me an offer when I have not visited in a while</span>
      </label>
      <button class="btn ghost wide" type="button" id="logoutBtn">Sign out</button>
    </div>`;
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
        await post(`/api/auth/customer/reservations/${b.dataset.cancelRes}/cancel`);
        toast("Reservation cancelled");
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
        (theme.discount_percent
          ? ` · ${theme.discount_percent}% off with code ${theme.coupon_code}` : "");
      g.classList.remove("hidden");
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
