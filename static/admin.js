/* /admin — owner dashboard (moved off the public page). */
initThemeToggle();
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

/* ------------------------------------------------------------ owner */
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


/* Already logged in? Load straight away. */
api("/api/owner/metrics").then(() => {
  $("#dashboard").classList.remove("hidden"); loadDashboard();
}).catch(() => {});
