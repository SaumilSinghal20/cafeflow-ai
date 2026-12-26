/* /admin — owner dashboard (moved off the public page). */
initThemeToggle();
let staffRole = null;  // B4: declared early, auto-login below uses it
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
    await post("/api/staff/login", f);
    $("#loginForm").classList.add("hidden");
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
  if (staffRole === "owner" || !staffRole) {
    try {
      const inactive = await api("/api/owner/inactive?days=45&limit=10");
      $("#inactiveList").innerHTML = `<p class="muted">${inactive.total} customers inactive 45+ days. Longest inactive:</p>` + table(inactive.customers);
    } catch { /* owner-only panel */ }
  }
  loadTokenSettings();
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
      `${r.recipients_messaged_mock} mock WhatsApp messages logged (nothing really sent). Valid till ${new Date(r.ends_on + "T12:00:00+05:30").toLocaleDateString("en-IN", {day:"numeric", month:"short", timeZone:"Asia/Kolkata"})}.`, true);
    loadDashboard();
  } catch (err) { msg($("#campaignMsg"), err.message, false); }
});


/* Already logged in? Load straight away. */
api("/api/owner/metrics").then(() => {
  $("#loginForm").classList.add("hidden");
  $("#dashboard").classList.remove("hidden"); loadDashboard();
}).catch(() => {});

/* ------------------------------------------------------------ B4 panels */
async function applyRole() {
  try {
    const { staff } = await api("/api/staff/me");
    staffRole = staff.role;
    $("#staffWho").textContent = `Signed in as ${staff.username} (${staff.role})`;
    document.querySelectorAll("[data-owner-only]").forEach((el) => {
      el.classList.toggle("hidden", staffRole !== "owner");
    });
  } catch { /* not signed in yet */ }
}
async function loadStaffPanel() {
  if (staffRole !== "owner") return;
  try {
    const { staff } = await api("/api/owner/staff");
    $("#staffList").innerHTML = `<table><thead><tr><th>User</th><th>Role</th><th>Active</th><th>Last login</th><th></th></tr></thead><tbody>${
      staff.map((u) => `<tr><td>${esc(u.username)}</td><td>${esc(u.role)}</td>
        <td>${u.active ? "yes" : "no"}</td><td>${esc(u.last_login_at || "—")}</td>
        <td><button class="btn ghost small" data-staff-toggle="${u.id}" data-active="${u.active}">${u.active ? "Deactivate" : "Activate"}</button>
        <button class="btn ghost small" data-staff-reset="${u.id}">Reset password</button></td></tr>`).join("")
    }</tbody></table>`;
    document.querySelectorAll("[data-staff-toggle]").forEach((b) =>
      b.addEventListener("click", async () => {
        const action = b.dataset.active === "true" ? "deactivate" : "activate";
        try { await post(`/api/owner/staff/${b.dataset.staffToggle}/${action}`); loadStaffPanel(); }
        catch (e) { msg($("#staffMsg"), e.message, false); }
      }));
    document.querySelectorAll("[data-staff-reset]").forEach((b) =>
      b.addEventListener("click", async () => {
        const pw = prompt("New password (8+ characters):");
        if (!pw) return;
        try {
          await post(`/api/owner/staff/${b.dataset.staffReset}/reset-password`, { password: pw });
          msg($("#staffMsg"), "Password reset.", true);
        } catch (e) { msg($("#staffMsg"), e.message, false); }
      }));
  } catch (e) { $("#staffList").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
$("#staffForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/owner/staff", f);
    msg($("#staffMsg"), `Staff ${r.staff.username} (${r.staff.role}) created.`, true);
    e.target.reset(); loadStaffPanel();
  } catch (err) { msg($("#staffMsg"), err.message, false); }
});

let themeParsed = null;
function renderThemePreview(p) {
  const el = $("#themePreview");
  el.classList.remove("hidden");
  const vars = Object.entries(p.vars || {}).map(([k, v]) => `${k}:${v}`).join(";");
  el.innerHTML = `<div class="theme-preview-inner" style="${esc(vars)}">
    <p class="eyebrow">${esc(p.label)} · ${esc(p.starts_on)} to ${esc(p.ends_on)} · effect: ${esc(p.effect)}</p>
    <h3>${esc(p.greeting)}</h3>
    <p>${p.discount_percent ? `${p.discount_percent}% off ${esc(p.category || "everything")}` : "No offer in prompt"} · Spotlight: ${esc(p.spotlight)}</p>
    <p class="muted small">Preview only — add your coupon code and activate. Auto-reverts after ${esc(p.ends_on)}.</p></div>`;
}
async function loadThemePanel() {
  try {
    const { theme } = await api("/api/owner/theme");
    $("#themeCurrent").textContent = theme
      ? `Active: ${theme.label} (${theme.starts_on} to ${theme.ends_on}) · code ${theme.coupon_code}`
      : "No festival theme active.";
  } catch { /* manager/owner only */ }
}
$("#themePreviewBtn").addEventListener("click", async () => {
  const f = Object.fromEntries(new FormData($("#themeForm")));
  try {
    themeParsed = await post("/api/owner/theme/preview", { prompt: f.prompt });
    renderThemePreview(themeParsed);
    msg($("#themeMsg"), "Preview ready. Enter your coupon code to activate.", true);
  } catch (e) { msg($("#themeMsg"), e.message, false); }
});
$("#themeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/owner/theme/activate", f);
    msg($("#themeMsg"), `${r.message} Code ${r.coupon_code} is live on the website.`, true);
    loadThemePanel(); loadDashboard();
  } catch (err) { msg($("#themeMsg"), err.message, false); }
});
$("#themeOffBtn").addEventListener("click", async () => {
  try {
    await post("/api/owner/theme/deactivate");
    msg($("#themeMsg"), "Theme turned off. Normal site restored.", true);
    loadThemePanel();
  } catch (e) { msg($("#themeMsg"), e.message, false); }
});

let deadSuggestion = null;
async function loadDeadHours() {
  try {
    const p = await api("/api/owner/dead-hours");
    deadSuggestion = p.suggestion;
    const slots = (p.quiet_slots || []).slice(0, 5).map((s) =>
      `<tr><td>${esc(s.weekday_name)}</td><td>${esc(s.time)}</td><td>~${s.occupancy_pct}% full</td><td>${s.avg_covers} avg covers</td></tr>`).join("");
    $("#deadHours").innerHTML = `
      ${p.suggestion ? `<p><strong>${esc(p.suggestion.angle)}:</strong> ${esc(p.suggestion.pitch)}</p>` : "<p>No quiet slot detected yet — more order history will sharpen this.</p>"}
      <p class="muted">${esc(p.segment_note)} Segment: <strong>${p.segment_size}</strong> customers.</p>
      ${slots ? `<div class="table-wrap"><table><thead><tr><th>Day</th><th>Time</th><th>Occupancy</th><th>Covers</th></tr></thead><tbody>${slots}</tbody></table></div>` : ""}`;
  } catch (e) { $("#deadHours").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
$("#deadForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.discount_percent = Number(f.discount_percent);
  if (deadSuggestion) {
    f.category = deadSuggestion.category;
    f.weekday_name = deadSuggestion.weekday_name;
    f.time = deadSuggestion.time;
  }
  try {
    const r = await post("/api/owner/dead-hours/approve", f);
    msg($("#deadMsg"),
      `Approved with your code ${r.coupon_code}: ${r.recipients_messaged_mock} mock WhatsApp messages logged to consent segment (valid till ${r.ends_on}).`, true);
    loadDashboard();
  } catch (err) { msg($("#deadMsg"), err.message, false); }
});

/* Hook B4 panels into dashboard load + role gating. */
const _loadDashboard = loadDashboard;
loadDashboard = async function () {
  await applyRole();
  await _loadDashboard();
  loadStaffPanel(); loadThemePanel(); loadDeadHours(); loadTokenSettings(); loadWhatsappPanel();
};

async function loadTokenSettings() {
  const form = $("#tokenSettingsForm"); if (!form || staffRole !== "owner") return;
  try {
    const s = await api("/api/owner/settings");
    form.token_small.value = s.token_small_paise / 100;
    form.token_large.value = s.token_large_paise / 100;
    form.token_late_policy.value = s.token_late_policy;
  } catch { /* owner only */ }
}
$("#tokenSettingsForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    await post("/api/owner/settings", {
      token_small_paise: Math.round(Number(f.token_small) * 100),
      token_large_paise: Math.round(Number(f.token_large) * 100),
      token_late_policy: f.token_late_policy });
    $("#tokenSettingsMsg").textContent = "Token policy saved.";
  } catch (err) { $("#tokenSettingsMsg").textContent = err.message; }
});

async function loadWhatsappPanel() {
  const box = $("#whatsappStatus"); if (!box || staffRole !== "owner") return;
  try {
    const r = await api("/api/owner/whatsapp/status");
    const w = r.whatsapp;
    box.innerHTML =
      `<p><strong>${w.cloud_configured ? "WhatsApp Cloud connected" : "Mock mode — nothing really sent"}</strong></p>` +
      `<p class="muted">Provider: ${w.provider}` +
      (w.phone_number_id_masked ? ` · Phone ID ${w.phone_number_id_masked}` : "") +
      `<br>OTP template: ${w.otp_template} (${w.otp_language})${w.otp_button ? " + copy-code button" : ""}` +
      `<br>Offer template: ${w.offer_template}` +
      `<br>Demo guard: ${w.demo_guard_active ? `on — ${w.demo_recipients_count} recipient(s) only` : "off"}` +
      ` · Text fallback: ${w.demo_text_fallback ? "on" : "off"}</p>`;
    const rows = (r.recent || []).map(m =>
      `<tr><td>${m.created_at}</td><td>${m.status}</td><td>${(m.detail || "").replace(/</g, "&lt;")}</td></tr>`).join("");
    $("#whatsappRecent").innerHTML = rows
      ? `<table><thead><tr><th>When</th><th>Status</th><th>Detail</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<p class="muted">No messages logged yet.</p>`;
  } catch { box.innerHTML = `<p class="muted">WhatsApp status unavailable.</p>`; }
}
$("#whatsappTestForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const phone = new FormData(e.target).get("phone");
  try {
    const r = await post("/api/owner/whatsapp/test", { phone });
    $("#whatsappMsg").textContent =
      `Test ${r.result.status}${r.result.detail ? " — " + r.result.detail : ""}`;
    loadWhatsappPanel();
  } catch (err) { $("#whatsappMsg").textContent = err.message; }
});
