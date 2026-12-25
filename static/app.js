const $ = (s) => document.querySelector(s);
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
};
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function msg(el, text, ok) { el.textContent = text; el.className = "form-msg " + (ok ? "ok" : "err"); }
function table(rows) {
  if (!rows || !rows.length) return "<p class='muted'>No rows.</p>";
  const cols = Object.keys(rows[0]);
  return `<table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>` +
    `<tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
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
       aria-label="${esc(t.name)}, ${esc(t.capacity)}${busyTables.has(t.id) ? ", likely taken today" : ""}${t.snap ? ", photo spot" : ""}">
      ${chairPositions(t).map(([cx, cy]) => `<circle class="chair" cx="${cx.toFixed(0)}" cy="${cy.toFixed(0)}" r="11"/>`).join("")}
      <circle class="top" cx="${t.x}" cy="${t.y}" r="${t.r}"/>
      <text x="${t.x}" y="${t.y + 5}">${t.id}</text>
      ${t.snap ? `<circle class="snap-dot" cx="${t.x + t.r * 0.78}" cy="${t.y - t.r * 0.78}" r="6"/>` : ""}
    </g>`).join("");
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
        <div><span>Status today</span><strong>${busy ? "Filling fast" : "Free to reserve"}</strong></div>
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
  if (scrollToReserve) $("#reserve").scrollIntoView({ behavior: "smooth" });
}

/* ------------------------------------------------------------ menu chapters */
let MENU = [];
const visitList = new Map();
const CHAPTERS = [
  { category: "Signature", title: "Signature", intro: "The drinks people cross Agra for. Start here.",
    img: PX(9454726, 1400), caption: "Taj Spanish Iced Latte", alt: "Espresso poured over cold milk and ice" },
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
  const data = await api("/api/cafe");
  MENU = data.menu.map((m) => ({ ...m, img: photoFor(m.img) }));
  renderMenu();
  renderOffers(data.offers);
  $("#timeSelect").innerHTML = data.time_slots.map((t) => `<option>${t}</option>`).join("");
  const dateInput = document.querySelector('#reserveForm input[name="date"]');
  // Cafe time (IST), not UTC: at 3 AM IST the UTC date is still yesterday,
  // which let people pick a past date. en-CA gives YYYY-MM-DD.
  dateInput.value = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  dateInput.min = dateInput.value;
  loadAvailability(dateInput.value);
  dateInput.addEventListener("change", () => loadAvailability(dateInput.value));
}
function renderOffers(offers) {
  $("#offersGrid").innerHTML = offers.length ? offers.map((o) =>
    `<div class="offer-row"><h3>${esc(o.title)}</h3>
     <div class="offer-code"><span class="code">${esc(o.coupon_code)}</span>
     <button type="button" class="copy-btn" data-copy="${esc(o.coupon_code)}">Copy code</button></div>
     <small>Valid till ${esc(o.ends_on)} · code set by the owner, never by the system</small></div>`).join("")
    : `<div class="offer-row"><h3>No live offers right now.</h3><small>The Spanish latte is still here.</small></div>`;
  document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast(`Code ${b.dataset.copy} copied`); }
    catch { toast(`Your code is ${b.dataset.copy}`); }
  }));
  $("#heroOffer").textContent = offers.length
    ? `${offers[0].title} — code ${offers[0].coupon_code} (till ${offers[0].ends_on})`
    : "Fresh coffee, warm croissants, quiet corners.";
}
async function loadAvailability(date) {
  const data = await api(`/api/availability?date=${date}`);
  const todayStr = new Date().toISOString().slice(0, 10);
  if (date === todayStr) {
    const open = data.slots.filter((x) => x.covers_left > 0);
    const seats = open.reduce((a, x) => a + Math.max(x.covers_left, 0), 0);
    $("#pulseSlots").textContent = open.length
      ? `${open.length} reservation slots left today · ${seats} seats`
      : "Reservations full today — walk-ins welcome";
    /* Demo floor tint: busiest slots imply some tables likely taken. */
    const totalCapacity = data.slots.length ? Math.max(...data.slots.map((s) => s.covers_left + (s.covers_booked || 0)), 40) : 40;
    const avgBookedRatio = data.slots.length
      ? data.slots.reduce((a, s) => a + Math.max(0, 1 - s.covers_left / totalCapacity), 0) / data.slots.length : 0;
    const busyCount = Math.round(avgBookedRatio * TABLES.length);
    const order = ["W2", "C2", "G1", "W1", "B1", "C1", "W3", "S2", "B3", "S1", "B2", "S3"];
    busyTables = new Set(order.slice(0, Math.min(busyCount, 6)));
    if (busyTables.has(selectedTable.id)) busyTables.delete(selectedTable.id);
    selectTable(selectedTable.id, false);
  }
  $("#availability").innerHTML = data.slots.map((s) =>
    `<button type="button" data-slot="${s.time}" ${s.covers_left <= 0 ? "disabled" : ""}>${s.time} · ${Math.max(s.covers_left, 0)} seats left</button>`).join("");
  document.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => {
    $("#timeSelect").value = b.dataset.slot;
    document.querySelectorAll("[data-slot]").forEach((x) => x.classList.toggle("selected", x === b));
  }));
}

/* ------------------------------------------------------------ forms */
const reserveFormRenderedAt = Date.now();
$("#reserveForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const seatPreference = f.seat_preference; delete f.seat_preference;
  f.party_size = Number(f.party_size);
  f.form_started_at = reserveFormRenderedAt;
  if (!currentCustomer) {
    msg($("#reserveMsg"), "Sign in with your phone first — it takes 20 seconds and confirms your booking.", false);
    openAccount("reserve");
    return;
  }
  try {
    const r = await post("/api/reservations", f);
    toast("Table reserved — see you soon");
    msg($("#reserveMsg"), `Reserved! Confirmation code ${r.confirmation_code} — ${r.date} at ${r.time} for ${r.party_size}${seatPreference ? ` · ${seatPreference}` : ""}.`, true);
    loadAvailability(f.date);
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

/* ------------------------------------------------------------ owner */
$("#ownerToggle").addEventListener("click", () => {
  $("#ownerPanel").classList.toggle("hidden");
  $("#ownerPanel").scrollIntoView({ behavior: "smooth" });
});
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    await post("/api/owner/login", f);
    msg($("#loginMsg"), "Logged in (demo).", true);
    $("#dashboard").classList.remove("hidden");
    loadDashboard();
  } catch (err) { msg($("#loginMsg"), err.message, false); }
});
async function loadDashboard() {
  const m = await api("/api/owner/metrics");
  const labels = { customers_total: "Synthetic customers", reservations_today: "Reservations today",
    reservations_upcoming: "Upcoming reservations", avg_rating: "Average rating",
    feedback_total: "Feedback entries", repeat_customers: "Repeat customers",
    new_customers_this_month: "New this month", inactive_45_days: "Inactive 45+ days",
    live_offers: "Live offers", redemptions_total: "Coupon redemptions" };
  $("#metrics").innerHTML = Object.entries(labels).map(([k, label]) =>
    `<div class="metric"><b>${esc(m[k])}</b><span>${label}</span></div>`).join("");
  const res = await api("/api/owner/reservations");
  $("#resList").innerHTML = table(res.reservations.slice(0, 10));
  const fb = await api("/api/owner/feedback");
  $("#fbList").innerHTML = table(fb.feedback.slice(0, 10));
  const inactive = await api("/api/owner/inactive?days=45&limit=10");
  $("#inactiveList").innerHTML = `<p class="muted">${inactive.total} customers inactive 45+ days. Longest inactive:</p>` + table(inactive.customers);
  loadOrdersPanel();
  loadQrPanel();
  loadSuspiciousPanel();
}

/* B3 owner panels: orders summary, printable table QRs, anti-prank watch */
const inr = (paise) => "₹" + (paise / 100).toLocaleString("en-IN");
async function loadOrdersPanel() {
  try {
    const o = await api("/api/owner/orders");
    const byStatus = Object.entries(o.by_status || {})
      .map(([s, n]) => `${n} ${s}`).join(" · ") || "no orders yet today";
    $("#ordersSummary").innerHTML = `
      <p><strong>${o.orders_today}</strong> orders today (${esc(byStatus)}) ·
      paid <strong>${inr(o.paid_revenue_paise)}</strong> ·
      cash pending <strong>${inr(o.pending_cash_paise)}</strong></p>
      ${o.recent_orders.length ? table(o.recent_orders.slice(0, 8).map((r) => ({
        order: "#" + r.id, table: r.table_label, status: r.status,
        payment: r.payment_status, total: inr(r.total_paise),
        items: r.items.map((i) => `${i.qty}× ${i.name}`).join(", "),
      }))) : '<p class="muted">No table orders yet — try the <a href="/order">demo ordering</a>.</p>'}
      <p class="muted small">${esc(o.note)}</p>`;
  } catch (e) { $("#ordersSummary").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
async function loadQrPanel() {
  try {
    const { tables } = await api("/api/owner/tables");
    $("#qrGrid").innerHTML = tables.map((t) => `
      <figure class="qr-card">
        <div class="qr-box" data-qr="${esc(location.origin + t.qr_path)}"></div>
        <figcaption><strong>Table ${esc(t.label)}</strong><br>
        <small>${esc(t.zone)} · seats ${t.seats}</small><br>
        <small><a href="${esc(t.qr_path)}">open order page</a></small></figcaption>
      </figure>`).join("");
    document.querySelectorAll("[data-qr]").forEach((el) => {
      if (window.QRCode) {
        new QRCode(el, { text: el.dataset.qr, width: 132, height: 132,
                         correctLevel: QRCode.CorrectLevel.M });
      } else {
        el.innerHTML = `<small>${esc(el.dataset.qr)}</small>`;
      }
    });
  } catch (e) { $("#qrGrid").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
async function loadSuspiciousPanel() {
  try {
    const s = await api("/api/owner/reservations/suspicious");
    const rows = s.suspicious_phones || s.phones || [];
    const ips = s.suspicious_ips || s.ips || [];
    $("#suspiciousList").innerHTML =
      (rows.length ? "<p><strong>Phones to watch</strong></p>" + table(rows.slice(0, 8)) : "") +
      (ips.length ? "<p><strong>Sources booking for many phones</strong></p>" + table(ips.slice(0, 8)) : "") ||
      '<p class="muted">Nothing suspicious right now. Holds, walk-in buffer and per-phone limits are guarding the book.</p>';
  } catch (e) { $("#suspiciousList").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
async function ask(query) {
  const r = await post("/api/owner/ask", { query });
  $("#askAnswer").textContent = r.answer;
  $("#askQueryRan").textContent = `Query ran: ${r.query_ran}`;
  $("#askRows").innerHTML = table(r.rows);
}
$("#askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await ask(e.target.query.value); } catch (err) { $("#askAnswer").textContent = err.message; }
});
document.querySelectorAll(".chips button").forEach((b) =>
  b.addEventListener("click", () => ask(b.dataset.q)));

/* Banner generator: background photo from Pexels CDN (CORS-enabled), exact
   text drawn by code. Coupon code comes only from the owner. */
const bannerImg = new Image();
bannerImg.crossOrigin = "anonymous";
bannerImg.src = PX(9454726, 1400);
function drawBanner(canvas, parsed, couponCode) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  if (bannerImg.complete && bannerImg.naturalWidth) {
    const scale = Math.max(W / bannerImg.naturalWidth, H / bannerImg.naturalHeight);
    const w = bannerImg.naturalWidth * scale, h = bannerImg.naturalHeight * scale;
    ctx.drawImage(bannerImg, (W - w) / 2, (H - h) / 2, w, h);
  } else { ctx.fillStyle = "#1d4633"; ctx.fillRect(0, 0, W, H); }
  const panelW = W * (W > H ? 0.46 : 0.86);
  ctx.fillStyle = "rgba(251,247,236,0.95)";
  ctx.fillRect(0, 0, panelW, H);
  ctx.fillStyle = "#1d4633";
  ctx.textBaseline = "middle";
  const x = panelW * 0.12;
  ctx.font = `500 ${H * 0.16}px Georgia, serif`;
  ctx.fillText(parsed.title, x, H * 0.34);
  ctx.font = `italic 500 ${H * 0.085}px Georgia, serif`;
  ctx.fillText(parsed.subtitle, x, H * 0.50);
  ctx.font = `${H * 0.045}px Helvetica, Arial, sans-serif`;
  ctx.fillStyle = "#7d6b57";
  ctx.fillText(parsed.duration_label.toUpperCase(), x, H * 0.62);
  if (couponCode) {
    ctx.strokeStyle = "#a9761f"; ctx.setLineDash([8, 6]); ctx.lineWidth = 2;
    const bw = panelW * 0.62, bh = H * 0.11, by = H * 0.72;
    ctx.strokeRect(x, by, bw, bh);
    ctx.setLineDash([]);
    ctx.fillStyle = "#1d4633";
    ctx.font = `bold ${H * 0.055}px Helvetica, Arial, sans-serif`;
    ctx.fillText(couponCode.toUpperCase(), x + bw * 0.08, by + bh / 2);
  }
}
async function previewBanner() {
  const f = Object.fromEntries(new FormData($("#bannerForm")));
  const parsed = await post("/api/owner/banners/parse", { prompt: f.prompt });
  const draw = () => { drawBanner($("#bannerWide"), parsed, f.coupon_code); drawBanner($("#bannerSquare"), parsed, f.coupon_code); };
  if (bannerImg.complete) draw(); else bannerImg.onload = draw;
  return parsed;
}
$("#previewBtn").addEventListener("click", async () => {
  try { await previewBanner(); msg($("#bannerMsg"), "Preview ready. Add your coupon code, then publish.", true); }
  catch (err) { msg($("#bannerMsg"), err.message, false); }
});
$("#bannerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/owner/banners/publish", f);
    msg($("#bannerMsg"), `Published with your code ${r.coupon_code}, live ${r.starts_on} to ${r.ends_on}. It now shows on the public site.`, true);
    await previewBanner();
    const data = await api("/api/offers"); renderOffers(data.offers);
    loadDashboard();
  } catch (err) { msg($("#bannerMsg"), err.message, false); }
});
function download(canvasId, name) {
  const a = document.createElement("a");
  a.download = name; a.href = $(canvasId).toDataURL("image/png"); a.click();
}
$("#dlWide").addEventListener("click", (e) => { e.preventDefault(); download("#bannerWide", "cafe-offer-banner-16x9.png"); });
$("#dlSquare").addEventListener("click", (e) => { e.preventDefault(); download("#bannerSquare", "cafe-offer-banner-square.png"); });

$("#campaignForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  ["inactive_days", "discount_percent", "valid_days"].forEach((k) => f[k] = Number(f[k]));
  f.name = "We miss you at Brew & Bean";
  try {
    const r = await post("/api/owner/campaigns", f);
    msg($("#campaignMsg"),
      `Campaign created with your code ${r.coupon_code}: ${r.segment_total} customers in segment, ` +
      `${r.recipients_messaged_mock} mock WhatsApp messages logged (nothing really sent). Valid till ${r.ends_on}.`, true);
    loadDashboard();
  } catch (err) { msg($("#campaignMsg"), err.message, false); }
});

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
makeDraggable($("#gallery"));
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
  const now = new Date(); const h = now.getHours() + now.getMinutes() / 60;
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

/* Ritual sticky photo */
const RITUAL = [
  { img: PX(312420), caption: "01 · The beans", alt: "Barista preparing coffee at Brew and Bean" },
  { img: PX(302897), caption: "02 · The pour", alt: "Barista pouring steamed milk from a steel pitcher" },
  { img: PX(9050557), caption: "03 · First sip", alt: "Ceramic cup of coffee with latte art on a saucer" },
];
const ritualObserver = new IntersectionObserver((entries) => {
  entries.forEach((e) => {
    if (!e.isIntersecting) return;
    const r = RITUAL[Number(e.target.dataset.ritual)]; if (!r) return;
    const img = $("#ritualImg");
    if (img && img.src !== r.img) {
      img.style.opacity = "0";
      setTimeout(() => { img.src = r.img; img.alt = r.alt; img.onload = () => img.style.opacity = "1"; setTimeout(() => img.style.opacity = "1", 400); }, 160);
    }
    $("#ritualCaption").textContent = r.caption;
  });
}, { threshold: 0.55 });
document.querySelectorAll(".ritual-step").forEach((el) => ritualObserver.observe(el));

/* Boot */
const _shot = new URLSearchParams(location.search);
if (_shot.has('shot')) { document.body.classList.add('shot');
  const y = Number(_shot.get('y') || 0);
  if (y) setTimeout(() => window.scrollTo(0, y), 350); }
selectTable("W2", false);
bindAddButtons();
loadCafe().catch((e) => console.error(e));

/* ---------------------------------------------------- customer auth */
let currentCustomer = null;
let authPhone = "";

function syncAuthUi() {
  $("#signInToggle").textContent = currentCustomer
    ? `Hi, ${currentCustomer.name.split(" ")[0]}` : "Sign in";
  const note = $("#reserveAuthNote");
  if (note) note.textContent = currentCustomer
    ? `Signed in as ${currentCustomer.name} (${currentCustomer.phone}). Free for up to 6 guests; your booking confirms instantly.`
    : "Free for up to 6 guests. Sign in with your phone to book — the code we send is your confirmation, and it keeps prank bookings out.";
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
      <div class="account-row"><span><strong>${esc(r.date)} · ${esc(r.time)}</strong>
        <small>${r.party_size} guests · ${esc(r.status)} · ${esc(r.confirmation_code)}</small></span>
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
