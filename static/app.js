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

/* ------------------------------------------------------------ public site */
let MENU = [];
const visitList = new Map();
function toast(text) {
  const t = $("#toast"); t.textContent = text; t.classList.remove("hidden");
  clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.add("hidden"), 2600);
}
function renderMenu(filter = "All") {
  const items = MENU.filter((m) => filter === "All" || m.category === filter);
  $("#menuGrid").innerHTML = items.map((m, i) => `
    <article class="menu-card" style="animation-delay:${Math.min(i * 55, 440)}ms">
      <div class="menu-photo">
        <img class="fade" src="${esc(m.img)}" alt="${esc(m.item)} at Brew and Bean" loading="lazy" onload="this.classList.add('loaded')">
        ${m.tag ? `<span class="menu-tag">${esc(m.tag)}</span>` : ""}
      </div>
      <div class="menu-body">
        <span class="menu-cat">${esc(m.category)}</span>
        <h3>${m.veg ? '<span class="veg-badge" title="Vegetarian" aria-label="Vegetarian"></span>' : ""}${esc(m.item)}</h3>
        <p class="menu-desc">${esc(m.desc || "")}</p>
        <p class="menu-notes">${esc(menuNote(m))}</p>
        <div class="menu-foot">
          <span class="menu-price">₹${m.price}</span>
          <button type="button" class="add-btn ${visitList.has(m.item) ? "added" : ""}" data-add="${esc(m.item)}"
            aria-label="Add ${esc(m.item)} to your list">${visitList.has(m.item) ? "✓" : "+"}</button>
        </div>
      </div>
    </article>`).join("");
  document.querySelectorAll("[data-add]").forEach((b) =>
    b.addEventListener("click", () => toggleListItem(b.dataset.add)));
}
function menuNote(m){
  const notes={"Taj Spanish Iced Latte":"tasting note · condensed milk, cocoa finish","Vietnamese Cold Brew":"tasting note · dark, sweet, slow","Basque Cheesecake":"tasting note · caramelised top, molten centre","Strawberry Matcha":"tasting note · ceremonial matcha, strawberry milk","Dirty Matcha":"tasting note · grassy matcha, espresso edge","Cold Brew Tonic":"tasting note · orange peel, bright bitterness","Butter Croissant":"baked at dawn · laminated over two days"};
  return notes[m.item] || (m.category==="Coffee" ? "house espresso blend · oat milk on request" : m.category==="All-Day Kitchen" ? "made to order · ask for Jain / less spicy" : "small batch · made to order");
}
function toggleListItem(name) {
  const item = MENU.find((m) => m.item === name); if (!item) return;
  if (visitList.has(name)) { visitList.delete(name); toast(`${name} removed from your list`); }
  else { visitList.set(name, item); toast(`${name} saved to your list`); }
  $("#listCount").textContent = visitList.size;
  const active = document.querySelector(".menu-tab.active");
  renderMenu(active ? active.dataset.filter : "All");
  renderList();
}
function renderList() {
  const items = [...visitList.values()];
  $("#listItems").innerHTML = items.length ? items.map((m) => `
    <div class="list-item"><div><strong>${esc(m.item)}</strong><br><small class="muted">${esc(m.category)}</small></div>
    <div>₹${m.price} <button type="button" data-remove="${esc(m.item)}">Remove</button></div></div>`).join("")
    : "<p class='muted'>Tap + on any menu item to save it for your visit.</p>";
  $("#listTotal").textContent = items.length
    ? `Estimated total ₹${items.reduce((a, m) => a + m.price, 0)}` : "";
  document.querySelectorAll("[data-remove]").forEach((b) =>
    b.addEventListener("click", () => toggleListItem(b.dataset.remove)));
}
const VIBES = {
  study: { img: "/img/study.jpg", alt: "Student working on a laptop by a cafe window with coffee",
    title: "The window seat, a plug point, no one rushing you.",
    body: "Settle in with something cold that lasts, a bake for the second hour, and Wi-Fi that keeps up.",
    picks: ["Vietnamese Cold Brew", "Butter Croissant", "Masala Chai"],
    time: "11 AM – 4 PM", table: "Window two-seater" },
  date: { img: "/img/friends.jpg", alt: "Two people laughing over coffee at a cafe counter",
    title: "Golden hour, two glasses, one shared dessert.",
    body: "Come as the light turns. Order the signature for both of you and split the cheesecake — or don't.",
    picks: ["Taj Spanish Iced Latte", "Strawberry Matcha", "Basque Cheesecake"],
    time: "5 – 7 PM", table: "Corner table, softer light" },
  friends: { img: "/img/friends2.jpg", alt: "Friends sharing coffee around a round cafe table",
    title: "The big table is yours. Order in rounds.",
    body: "Matcha for one, cold brew tonic for another, pasta in the middle. Nobody has to agree on anything.",
    picks: ["Dirty Matcha", "Cold Brew Tonic", "Pesto Pasta"],
    time: "12 – 3 PM, weekends", table: "Round table for 4–6" },
  quick: { img: "/img/barista.jpg", alt: "Barista pouring latte art into a cup",
    title: "In, caffeinated, out — in ten minutes.",
    body: "Order at the counter, watch it being poured, take the croissant to go if the day is moving fast.",
    picks: ["Cappuccino", "Butter Croissant", "Cold Brew Tonic"],
    time: "10 AM – 12 PM", table: "Counter seat" },
};
function renderVibe(key) {
  const v = VIBES[key]; if (!v) return;
  const picks = v.picks.map((name) => MENU.find((m) => m.item === name)).filter(Boolean);
  $("#vibePanel").innerHTML = `
    <div class="vibe-photo"><img src="${v.img}" alt="${esc(v.alt)}" loading="lazy"></div>
    <div class="vibe-body">
      <h3>${esc(v.title)}</h3><p>${esc(v.body)}</p>
      <ul class="vibe-picks">${picks.map((m) =>
        `<li><span>${esc(m.item)}</span><b>₹${m.price}</b></li>`).join("")}</ul>
      <div class="vibe-meta">
        <span>Best time<strong>${esc(v.time)}</strong></span>
        <span>Ask for<strong>${esc(v.table)}</strong></span>
      </div>
      <a class="btn" href="#reserve">Reserve for this</a>
    </div>`;
}
async function loadCafe() {
  $("#menuGrid").innerHTML = Array.from({ length: 8 }, () => '<div class="shimmer"></div>').join("");
  const data = await api("/api/cafe");
  MENU = data.menu;
  renderMenu("All");
  renderVibe("study");
  renderOffers(data.offers);
  $("#timeSelect").innerHTML = data.time_slots.map((t) => `<option>${t}</option>`).join("");
  const dateInput = document.querySelector('#reserveForm input[name="date"]');
  dateInput.value = new Date().toISOString().slice(0, 10);
  dateInput.min = dateInput.value;
  loadAvailability(dateInput.value);
  dateInput.addEventListener("change", () => loadAvailability(dateInput.value));
}
function renderOffers(offers) {
  $("#offersGrid").innerHTML = offers.length ? offers.map((o) =>
    `<div class="offer-card"><h3>${esc(o.title)}</h3>
     <div class="code-row"><span class="code">${esc(o.coupon_code)}</span>
     <button type="button" class="copy-btn" data-copy="${esc(o.coupon_code)}">Copy code</button></div>
     <p><small>Valid till ${esc(o.ends_on)} · code set by the owner</small></p></div>`).join("")
    : "<p class='muted'>No live offers right now. The Spanish latte is still here.</p>";
  document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast(`Code ${b.dataset.copy} copied`); }
    catch { toast(`Your code is ${b.dataset.copy}`); }
  }));
  const pulseOffer=$("#pulseOffer"); if(pulseOffer) pulseOffer.textContent=offers.length?`${offers[0].title} · ${offers[0].coupon_code}`:"No live offer today";
  $("#heroOffer").textContent = offers.length
    ? `Live offer: ${offers[0].title} — use code ${offers[0].coupon_code} (till ${offers[0].ends_on})`
    : "Fresh coffee, warm croissants, quiet corners.";
}
async function loadAvailability(date) {
  const data = await api(`/api/availability?date=${date}`);
  const todayStr=new Date().toISOString().slice(0,10);
  if(date===todayStr){const open=data.slots.filter(x=>x.covers_left>0);const seats=open.reduce((a,x)=>a+Math.max(x.covers_left,0),0);
    const el=$("#pulseSlots"); if(el) el.textContent=open.length?`${open.length} reservation slots left today · ${seats} seats`:"Reservations full today — walk-ins welcome";}
  $("#availability").innerHTML = data.slots.map((s) =>
    `<button type="button" data-slot="${s.time}" ${s.covers_left <= 0 ? "disabled" : ""}>${s.time} · ${Math.max(s.covers_left, 0)} seats left</button>`).join("");
  document.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => {
    $("#timeSelect").value = b.dataset.slot;
    document.querySelectorAll("[data-slot]").forEach((x) => x.classList.toggle("selected", x === b));
  }));
}

$("#reserveForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const seatPreference=f.seat_preference; delete f.seat_preference;
  f.party_size = Number(f.party_size);
  try {
    const r = await post("/api/reservations", f);
    toast("Table reserved — see you soon"); msg($("#reserveMsg"), `Reserved! Confirmation code ${r.confirmation_code} — ${r.date} at ${r.time} for ${r.party_size}${seatPreference?` · seat preference: ${seatPreference}`:""}.`, true);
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

/* ------------------------------------------------------------------- chat */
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

/* ------------------------------------------------------------------ owner */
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

/* --------------------------------------------------------- banner generator */
const bannerImg = new Image();
bannerImg.crossOrigin = "anonymous";
bannerImg.onerror = () => {
  const fb = (window.__cafeflowPhotoFallback || {})["iced-latte.jpg"];
  if (fb && bannerImg.src !== fb) bannerImg.src = fb;
};
bannerImg.src = "/banner.webp";
function drawBanner(canvas, parsed, couponCode) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  // Background photo (AI-generated demo asset), cropped to fill.
  const scale = Math.max(W / bannerImg.width, H / bannerImg.height);
  const w = bannerImg.width * scale, h = bannerImg.height * scale;
  ctx.drawImage(bannerImg, (W - w) / 2, (H - h) / 2, w, h);
  // Cream panel on the left for exact, readable text (drawn by code, not AI).
  const panelW = W * (W > H ? 0.46 : 0.86);
  ctx.fillStyle = "rgba(250,246,239,0.94)";
  ctx.fillRect(0, 0, panelW, H);
  ctx.fillStyle = "#1e4634";
  ctx.textBaseline = "middle";
  const x = panelW * 0.12;
  ctx.font = `500 ${H * 0.16}px Georgia, serif`;
  ctx.fillText(parsed.title, x, H * 0.34);
  ctx.font = `italic 500 ${H * 0.085}px Georgia, serif`;
  ctx.fillText(parsed.subtitle, x, H * 0.50);
  ctx.font = `${H * 0.045}px Helvetica, Arial, sans-serif`;
  ctx.fillStyle = "#6b6f63";
  ctx.fillText(parsed.duration_label.toUpperCase(), x, H * 0.62);
  if (couponCode) {
    ctx.strokeStyle = "#b07d2b"; ctx.setLineDash([8, 6]); ctx.lineWidth = 2;
    const bw = panelW * 0.62, bh = H * 0.11, by = H * 0.72;
    ctx.strokeRect(x, by, bw, bh);
    ctx.setLineDash([]);
    ctx.fillStyle = "#1e4634";
    ctx.font = `bold ${H * 0.055}px Helvetica, Arial, sans-serif`;
    ctx.fillText(couponCode.toUpperCase(), x + bw * 0.08, by + bh / 2);
  }
}
async function previewBanner() {
  const f = Object.fromEntries(new FormData($("#bannerForm")));
  const parsed = await post("/api/owner/banners/parse", { prompt: f.prompt });
  const draw = () => {
    drawBanner($("#bannerWide"), parsed, f.coupon_code);
    drawBanner($("#bannerSquare"), parsed, f.coupon_code);
  };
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

/* ---------------------------------------------------------------- campaign */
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


/* ------------------------------------------------------- interactions */
document.querySelectorAll(".menu-tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".menu-tab").forEach((x) => x.classList.toggle("active", x === b));
  renderMenu(b.dataset.filter);
}));
document.querySelectorAll(".vibe-tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".vibe-tab").forEach((x) => {
    x.classList.toggle("active", x === b);
    x.setAttribute("aria-selected", String(x === b));
  });
  renderVibe(b.dataset.vibe);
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
}, { threshold: 0.12 });
document.querySelectorAll(".reveal").forEach((el) => revealObserver.observe(el));

let ticking = false;
window.addEventListener("scroll", () => {
  if (ticking) return; ticking = true;
  requestAnimationFrame(() => {
    $("#topbar").classList.toggle("compact", window.scrollY > 40);
    if (!reducedMotion) {
      document.querySelectorAll("[data-parallax]").forEach((el) => {
        const r = el.parentElement.getBoundingClientRect();
        const offset = (r.top + r.height / 2 - window.innerHeight / 2) * Number(el.dataset.parallax);
        el.style.translate = `0 ${offset.toFixed(1)}px`;
      });
    }
    ticking = false;
  });
}, { passive: true });

const gallery = $("#gallery");
let drag = null;
gallery.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, left: gallery.scrollLeft }; });
window.addEventListener("pointermove", (e) => { if (drag) gallery.scrollLeft = drag.left - (e.clientX - drag.x); });
window.addEventListener("pointerup", () => { drag = null; });

loadCafe().catch((e) => console.error(e));


/* ------------------------------------------------- theme, day, ritual, seats, pulse */
function syncThemeButton(){
  const dark=document.documentElement.dataset.theme==="dark";
  const b=$("#themeToggle"); if(!b) return;
  b.setAttribute("aria-pressed",String(dark));
  b.setAttribute("aria-label",dark?"Switch to light mode":"Switch to dark mode");
}
$("#themeToggle")?.addEventListener("click",()=>{
  const next=document.documentElement.dataset.theme==="dark"?"light":"dark";
  document.documentElement.dataset.theme=next;
  try{localStorage.setItem("cafeflow-theme",next);}catch(e){}
  syncThemeButton();
  toast(next==="dark"?"Night mode — espresso dark":"Daylight mode");
});
syncThemeButton();

const DAY_MOODS=[
 {key:"morning",from:10,to:13,label:"Morning",caption:"Morning · first bakes",img:"/img/croissant.jpg",alt:"Croissant and coffee in morning cafe light",
  hero:["Slow coffee,","golden light,","no rush."],lede:"Croissants out of the oven, first espresso of the day, and Fatehabad Road still waking up.",
  title:"Morning, golden and unhurried",body:"Croissants are still warm, the espresso machine is finding its rhythm, and the window tables catch the best light in Agra.",
  picks:["Taj Spanish Iced Latte","Butter Croissant","Cappuccino"],table:"Window two-seater",wait:"Kitchen wait · about 8 min"},
 {key:"afternoon",from:13,to:17,label:"Afternoon",caption:"Afternoon · study light",img:"/img/study.jpg",alt:"Student studying by a cafe window in afternoon light",
  hero:["Long afternoons,","cold coffee,","chapter four."],lede:"Plug points, patient Wi-Fi and drinks built to last through a study session or a slow lunch.",
  title:"Afternoon, built for staying",body:"The lunch plates land, laptops open, and nobody hovers over your table. This is Brew & Bean at its most useful.",
  picks:["Vietnamese Cold Brew","Pesto Pasta","Strawberry Matcha"],table:"Study plug-point",wait:"Kitchen wait · about 12 min"},
 {key:"evening",from:17,to:20.5,label:"Evening",caption:"Evening · date warmth",img:"/img/friends.jpg",alt:"Friends laughing over coffee in warm evening cafe light",
  hero:["Golden hour,","two glasses,","one dessert."],lede:"The light turns amber, the signature comes out in pairs, and the corner tables fill first.",
  title:"Evening, warm and a little romantic",body:"Come as the sun drops over Tajganj. Order the signature for both of you and split the cheesecake — or do not.",
  picks:["Taj Spanish Iced Latte","Strawberry Matcha","Basque Cheesecake"],table:"Corner date table",wait:"Kitchen wait · about 15 min"},
 {key:"night",from:20.5,to:23.01,label:"Night",caption:"Night · espresso dark",img:"/img/hero-interior.jpg",alt:"Cafe interior glowing warmly at night",
  hero:["After dark,","espresso,","low voices."],lede:"Dessert, decaf if you must, and the last slow hour before we close at eleven.",
  title:"Night, espresso dark",body:"The room glows, the bakes case is down to the good slices, and every table sounds like a secret. Try dark mode — it suits this hour.",
  picks:["Basque Cheesecake","Masala Chai","Dirty Matcha"],table:"Corner table, softer light",wait:"Kitchen wait · about 10 min"},
];
function moodForHour(h){return DAY_MOODS.find(m=>h>=m.from&&h<m.to)||(h<10?DAY_MOODS[0]:DAY_MOODS[3]);}
function fmtHour(h){const hh=Math.floor(h),mm=h%1?30:0;const ap=hh>=12?"PM":"AM";const d=hh%12||12;return `${d}:${mm?"30":"00"} ${ap}`;}
function setDayMood(hour,updateHero=true){
  const m=moodForHour(hour); document.body.dataset.mood=m.key;
  const slider=$("#daySlider"); if(slider) slider.value=hour;
  $("#dayTime").textContent=fmtHour(hour);
  $("#dayTitle").textContent=m.title; $("#dayBody").textContent=m.body;
  $("#dayCaption").textContent=m.caption; $("#dayTable").textContent=m.table;
  const img=$("#dayImg");
  if(img && !img.src.endsWith(m.img)){img.style.opacity="0";setTimeout(()=>{img.src=m.img;img.alt=m.alt;img.onload=()=>img.style.opacity="1";setTimeout(()=>img.style.opacity="1",350);},180);}
  $("#dayPicks").innerHTML=m.picks.map(name=>{const item=MENU.find(x=>x.item===name);
    return `<li><span>${esc(name)}</span><b>${item?"₹"+item.price:""}</b></li>`;}).join("");
  document.querySelectorAll("[data-day-hour]").forEach(b=>b.classList.toggle("active",moodForHour(Number(b.dataset.dayHour)).key===m.key));
  const wait=$("#pulseWait"); if(wait) wait.textContent=m.wait+" (demo estimate)";
  if(updateHero){
    $("#heroTitle").innerHTML=`${esc(m.hero[0])}<br><em>${esc(m.hero[1])}</em><br>${esc(m.hero[2])}`;
    $("#heroLede").textContent=m.lede;
    $("#heroEyebrow").textContent=`Fatehabad Road · Tajganj, Agra · ${m.label}`;
  }
}
$("#daySlider")?.addEventListener("input",e=>setDayMood(Number(e.target.value)));
document.querySelectorAll("[data-day-hour]").forEach(b=>b.addEventListener("click",()=>setDayMood(Number(b.dataset.dayHour))));
(function initDay(){
  const now=new Date(); const h=now.getHours()+now.getMinutes()/60;
  setDayMood(Math.min(23,Math.max(10,h)));
  const open=h>=10&&h<23; const el=$("#pulseOpen");
  if(el){el.innerHTML=`<span class="pulse-dot ${open?"":"closed"}"></span>${open?"Open now · closes 11 PM":"Closed · opens 10 AM"}`;}
})();

const RITUAL=[
 {img:"/img/barista.jpg",caption:"01 · The beans",alt:"Barista preparing coffee at Brew and Bean"},
 {img:"/img/iced-latte.jpg",caption:"02 · The pour",alt:"Espresso poured slow over milk and ice"},
 {img:"/img/cappuccino.jpg",caption:"03 · First sip",alt:"Finished coffee with latte art on a wooden table"},
];
const ritualObserver=new IntersectionObserver(entries=>{
  entries.forEach(e=>{if(!e.isIntersecting)return;const r=RITUAL[Number(e.target.dataset.ritual)];if(!r)return;
    const img=$("#ritualImg"); if(img&&!img.src.endsWith(r.img)){img.style.opacity="0";setTimeout(()=>{img.src=r.img;img.alt=r.alt;img.onload=()=>img.style.opacity="1";setTimeout(()=>img.style.opacity="1",350);},160);}
    $("#ritualCaption").textContent=r.caption;});
},{threshold:.55});
document.querySelectorAll(".ritual-step").forEach(el=>ritualObserver.observe(el));

document.querySelectorAll(".seat-card").forEach(card=>card.addEventListener("click",()=>{
  document.querySelectorAll(".seat-card").forEach(x=>{x.classList.toggle("selected",x===card);x.setAttribute("aria-checked",String(x===card));});
  const seat=card.dataset.seat;
  $("#seatPreference").value=seat;
  $("#seatNote").innerHTML=`Seat preference: <strong>${esc(seat)}</strong> — added to your reservation below.`;
  toast(`${seat} selected`);
}));
