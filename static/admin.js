/* /admin — owner dashboard (moved off the public page). */
initThemeToggle();
let staffRole = null;  // B4: declared early, auto-login below uses it
function msg(el, text, ok) { el.textContent = text; el.className = "form-msg " + (ok ? "ok" : "err"); }
function table(rows) {
  if (!rows || !rows.length) return "<p class='muted'>No rows.</p>";
  const cols = [...new Set(rows.flatMap((r) => Object.keys(r)))];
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
  await loadReservationsPanel();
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

/* Discretionary token refund (owner/manager only; server 403s cashier/
   kitchen). Token only — there is deliberately no food refund control
   anywhere: food payment is non-refundable. Reason is required and the
   refund is audit-logged server-side (token_refunds in payments). */
function canRefundToken() {
  /* Hide for known non-owner/manager roles; if the role is not known yet,
     show it and let the server's 403 be the guard. */
  return !staffRole || staffRole === "owner" || staffRole === "manager";
}
function tokenRefundEligible(r) {
  return Number(r && r.token_amount_paise) > 0
    && ["paid", "kept", "credit"].includes(r.token_status);
}
function tokenRefundFormHtml(r) {
  if (!tokenRefundEligible(r)) return "";
  if (!canRefundToken())
    return '<small class="muted">Token refund: owner/manager only</small>';
  return `<form class="token-refund-form" data-refund-token-form="${esc(r.id)}">
    <input name="reason" required minlength="3" maxlength="500"
      placeholder="Reason (required)"
      aria-label="Reason for refunding the token on reservation ${esc(r.confirmation_code || r.id)}">
    <button class="btn ghost small" type="submit">Refund token ${inr(Number(r.token_amount_paise))}</button>
  </form>`;
}
function setTokenRefundMsg(text, ok) {
  ["#tokenRefundMsg", "#resRefundMsg"].forEach((sel) => {
    const el = $(sel); if (el) msg(el, text, ok);
  });
}
document.addEventListener("submit", async (e) => {
  const form = e.target.closest && e.target.closest("[data-refund-token-form]");
  if (!form) return;
  e.preventDefault();
  const reservationId = form.dataset.refundTokenForm;
  const reason = String(new FormData(form).get("reason") || "").trim();
  if (reason.length < 3) {
    setTokenRefundMsg("A reason note is required for a token refund.", false);
    form.querySelector('[name="reason"]')?.focus();
    return;
  }
  const btn = form.querySelector('button[type="submit"]');
  if (btn) { btn.disabled = true; btn.textContent = "Refunding token…"; }
  try {
    const r = await post(`/api/owner/reservations/${reservationId}/refund-token`,
      { reason });
    await Promise.allSettled([loadPaymentsPanel(), loadReservationsPanel()]);
    setTokenRefundMsg(
      `Token refunded: ${inr(Number(r.refund_amount_paise || 0))} for reservation ` +
      `#${r.id ?? reservationId} by ${r.staff_username || "staff"}` +
      `${r.staff_role ? ` (${r.staff_role})` : ""}. ` +
      `${r.note || "Token only — food payment remains non-refundable."}` +
      `${r.mock_refund ? " Mock refund — no real money moved." : ""}`, true);
  } catch (err) {
    setTokenRefundMsg(err.message, false);
    if (btn) { btn.disabled = false; btn.textContent = "Refund token"; }
  }
});
function renderReservations(reservations) {
  const box = $("#resList"); if (!box) return;
  if (!reservations.length) {
    box.innerHTML = '<p class="muted">No reservations yet.</p>';
    return;
  }
  box.innerHTML = `<table><thead><tr>
    <th>Guest</th><th>When</th><th>Table</th><th>Status</th><th>Ref</th>
    <th>Token</th><th>Token refund</th></tr></thead><tbody>${
    reservations.map((r) => `<tr>
      <td>${esc(r.name || "—")}<br><small class="muted">${esc(r.phone || "")}</small></td>
      <td>${esc(r.date || "—")} ${esc(r.time || "")}</td>
      <td>${esc(r.table_code || "—")} · ${esc(r.party_size ?? "—")} guests</td>
      <td>${esc(r.status || "—")}</td>
      <td>${esc(r.confirmation_code || r.id)}</td>
      <td>${Number(r.token_amount_paise) > 0
        ? `${inr(Number(r.token_amount_paise))}<br><small class="muted">${esc(r.token_status || "")}</small>`
        : "—"}</td>
      <td>${tokenRefundFormHtml(r) || '<small class="muted">—</small>'}</td>
    </tr>`).join("")}</tbody></table>`;
}
async function loadReservationsPanel() {
  try {
    const res = await api("/api/owner/reservations");
    renderReservations((res.reservations || []).slice(0, 10));
    return res.reservations || [];
  } catch (e) {
    const box = $("#resList");
    if (box) box.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    return [];
  }
}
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
      '<p class="muted">Nothing suspicious right now. 10-minute seat holds, walk-in buffer and per-phone limits are guarding the book.</p>';
  } catch (e) { $("#suspiciousList").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
/* Payments card: recent payments + token report + welcome coupon usage.
   Field names are read defensively so extra server fields never break it. */
function humanKey(k) {
  return String(k).replace(/_paise$/, "").replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
async function loadPaymentsPanel() {
  const box = $("#paymentsPanel"); if (!box) return;
  try {
    const [d, reservations] = await Promise.all([
      api("/api/owner/payments"),
      api("/api/owner/reservations")
        .then((r) => r.reservations || []).catch(() => []),
    ]);
    const payments = d.payments || [];
    const tokenRefunds = d.token_refunds || [];
    const refundable = reservations.filter(tokenRefundEligible);
    const tokenReport = d.token_report || {};
    const welcome = d.welcome || {};
    const tokenRows = Object.entries(tokenReport).map(([k, v]) => ({
      measure: humanKey(k),
      value: /_paise$/.test(k) && typeof v === "number" ? inr(v) : v,
    }));
    const issued = Number(welcome.issued || 0), used = Number(welcome.used || 0);
    box.innerHTML = `
      <div class="metrics" style="margin-bottom:1rem">
        <div class="metric"><b>${issued}</b><span>Welcome coupons issued</span></div>
        <div class="metric"><b>${used}</b><span>Welcome coupons used${issued ? ` (${Math.round(used / issued * 100)}%)` : ""}</span></div>
        <div class="metric"><b>${payments.length}</b><span>Recent payments shown</span></div>
      </div>
      ${tokenRows.length ? `<h4 class="settings-subhead">Booking token report (future table-only bookings)</h4>
        <div class="table-wrap">${table(tokenRows)}</div>` : ""}
      <h4 class="settings-subhead">Refund a booking token (owner/manager discretion)</h4>
      <p class="muted small">Token only, with a reason — every refund is audit-logged below. Food payment is non-refundable; there is no food refund.</p>
      ${refundable.length ? refundable.map((r) => `
        <div class="token-refund-row">
          <span><strong>${esc(r.confirmation_code || ("#" + r.id))}</strong> · ${esc(r.name || "—")} · ${esc(r.date || "")} ${esc(r.time || "")} · Table ${esc(r.table_code || "—")}
          <br><small class="muted">Token ${inr(Number(r.token_amount_paise))} · ${esc(r.token_status)}</small></span>
          ${tokenRefundFormHtml(r)}
        </div>`).join("")
        : '<p class="muted">No refundable tokens right now — a token shows here while it is paid, kept or in credit.</p>'}
      <h4 class="settings-subhead">Token refund audit</h4>
      ${tokenRefunds.length ? `<div class="table-wrap">${table(tokenRefunds.map((a) => ({
        who: `${a.staff_username || "—"}${a.staff_role ? ` (${a.staff_role})` : ""}`,
        when: a.created_at || "—",
        amount: a.amount_paise != null ? inr(Number(a.amount_paise)) : "—",
        reason: a.reason || "—",
        reservation: a.reservation_id != null ? "#" + a.reservation_id : "—",
        via: `${a.provider || "—"}${a.mock ? " (mock)" : ""}`,
      })))}</div>` : '<p class="muted">No discretionary token refunds yet.</p>'}
      <h4 class="settings-subhead">Recent payments</h4>
      ${payments.length ? `<div class="table-wrap">${table(payments.slice(0, 15).map((p) => ({
        when: p.created_at || p.paid_at || p.date || "—",
        customer: p.customer_name || p.name || p.phone_masked || p.phone || "—",
        for: p.kind || p.type || p.purpose || p.description || "—",
        method: p.method || p.payment_method || p.provider || "—",
        status: p.status || p.payment_status || "—",
        coupon: p.coupon_code || (p.coupon_codes || [])[0] || "—",
        amount: p.amount_paise != null ? inr(p.amount_paise)
          : p.total_paise != null ? inr(p.total_paise) : "—",
        ref: p.confirmation_code || p.reservation_id || p.order_id || p.id || "—",
      })))}</div>` : '<p class="muted">No payments yet — table-only tokens, non-refundable food pre-orders and table payments will appear here.</p>'}`;
  } catch (e) { box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
$("#paymentsRefresh")?.addEventListener("click", loadPaymentsPanel);
let askState = { query: "", offset: 0, rows: [] };
async function ask(query, append = false) {
  if (!append) askState = { query, offset: 0, rows: [] };
  const r = await post("/api/owner/ask",
    { query, limit: 20, offset: askState.offset });
  askState.rows = append ? askState.rows.concat(r.rows || []) : (r.rows || []);
  askState.offset += (r.rows || []).length;
  $("#askAnswer").textContent = r.answer;
  const range = r.date_range ? ` · ${r.date_range.label} (${r.date_range.start} to ${r.date_range.end})` : "";
  $("#askQueryRan").textContent =
    `Intent: ${r.intent} · Provider: ${r.provider || "rules"}${range} · ${r.timing_ms ?? "?"}ms${r.cache_hit ? " · cached" : ""} · Query ran: ${r.query_ran}`;
  let html = table(askState.rows);
  if (r.reallocations && r.reallocations.length)
    html += "<p><strong>Late-guest allotments</strong></p>" + table(r.reallocations);
  if (r.active_orders && r.active_orders.length)
    html += "<p><strong>Active kitchen queue</strong></p>" + table(r.active_orders);
  if (r.bookings && r.bookings.length)
    html += "<p><strong>Bookings</strong></p>" + table(r.bookings);
  if (r.orders && r.orders.length)
    html += "<p><strong>Orders</strong></p>" + table(r.orders);
  $("#askRows").innerHTML = html;
  $("#askMoreBtn")?.classList.toggle("hidden", !r.has_more);
}
$("#askMoreBtn")?.addEventListener("click", () =>
  ask(askState.query, true).catch((e) => { $("#askAnswer").textContent = e.message; }));
async function loadAiStatus() {
  try {
    const st = await api("/api/owner/ai/status");
    $("#aiProviderStatus").textContent =
      `Groq intent/copy: ${st.groq_configured ? "connected (" + st.groq_model + ")" : "not configured — rule-based parser"} · ` +
      `Gemini banner image: ${st.gemini_configured ? "connected (" + st.gemini_image_model + ")" : "not configured — theme-pack photo"}. Keys stay on the server.`;
  } catch { $("#aiProviderStatus").textContent = ""; }
}
$("#askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button[type=submit]");
  btn.disabled = true; btn.textContent = "Checking…";
  $("#askAnswer").textContent = "Checking your cafe data…";
  try { await ask(e.target.query.value); }
  catch (err) { $("#askAnswer").textContent = err.message; }
  finally { btn.disabled = false; btn.textContent = "Ask"; }
});
document.querySelectorAll(".chips button").forEach((b) =>
  b.addEventListener("click", () => ask(b.dataset.q)));

/* AI Banner Designer: prompt -> preview (SVG template) -> owner coupon ->
   publish live to homepage + QR ordering. SVG rendered via data URI so
   owner text can never inject markup into the page. */
let bannerTemplateId = null;
function svgImg(svg, alt) {
  return `<img class="banner-svg" alt="${esc(alt || "Banner preview")}" src="data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}">`;
}
async function loadBannerHistory() {
  if (staffRole !== "owner") return;
  try {
    const { banners, active } = await api("/api/owner/banners/design/history");
    $("#bannerHistory").innerHTML = banners.length ? `<table><thead><tr>
      <th>Version</th><th>Headline</th><th>Code</th><th>Dates</th><th>Status</th><th>Image</th><th></th></tr></thead><tbody>${
      banners.map((b) => `<tr><td>v${b.version}${active && active.id === b.id ? " · live" : ""}</td>
        <td>${esc(b.headline)}</td><td>${esc(b.coupon_code || "—")}</td>
        <td>${esc(b.starts_on)} to ${esc(b.ends_on)}</td><td>${esc(b.status)}</td>
        <td>${b.image_kind === "gemini" ? "Gemini AI" : "pack photo"}</td>
        <td>${b.status === "deleted" ? '<span class="muted">deleted</span>' : `
          ${b.status === "published"
            ? `<button class="btn ghost small" data-banner-unpublish="${b.id}">Pause</button>`
            : (b.coupon_code ? `<button class="btn ghost small" data-banner-rollback="${b.id}">Rollback to this</button>` : "")}
          <button class="btn danger-btn small" data-banner-delete="${b.id}">Delete</button>`}
        </td></tr>`).join("")}</tbody></table>`
      : '<p class="muted">No banner versions yet — design your first above.</p>';
    document.querySelectorAll("[data-banner-unpublish]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const r = await post(`/api/owner/banners/design/${btn.dataset.bannerUnpublish}/unpublish`);
          msg($("#bannerDesignMsg"), r.message, true); loadBannerHistory();
        } catch (e) { msg($("#bannerDesignMsg"), e.message, false); }
      }));
    document.querySelectorAll("[data-banner-delete]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (!window.confirm("Delete this banner? It is removed from the website immediately. History and coupon stay unless you delete the coupon too.")) return;
        try {
          const r = await post(`/api/owner/banners/design/${btn.dataset.bannerDelete}/delete`);
          msg($("#bannerDesignMsg"), r.message, true);
          loadBannerHistory(); loadMenuManager();
        } catch (e) { msg($("#bannerDesignMsg"), e.message, false); }
      }));
    document.querySelectorAll("[data-banner-rollback]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const r = await post(`/api/owner/banners/design/${btn.dataset.bannerRollback}/rollback`);
          msg($("#bannerDesignMsg"), r.message, true); loadBannerHistory();
        } catch (e) { msg($("#bannerDesignMsg"), e.message, false); }
      }));
  } catch (e) { $("#bannerHistory").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
let bannerPollTimer = null;
function renderBannerPreview(b) {
  const box = $("#bannerDesignPreview");
  box.classList.remove("hidden");
  box.innerHTML = svgImg(b.svg, b.headline) +
    (b.terms ? `<p class="rules-terms">${esc(b.terms)}</p>` : "") +
    `<p class="muted small">v${b.version} · ${esc(b.layout)} layout · ${esc(b.image_label)} · provider: ${esc(b.provider)} · live ${esc(b.starts_on)} to ${esc(b.ends_on)} if published.` +
    (b.generation_status === "pending" ? " <strong>AI image/copy generating in background…</strong>" : "") + "</p>";
}
function pollBanner(templateId) {
  clearTimeout(bannerPollTimer);
  let tries = 0;
  const tick = async () => {
    try {
      const b = await api(`/api/owner/banners/design/${templateId}/status`);
      renderBannerPreview(b);
      if (b.generation_status === "pending" && ++tries < 25)
        bannerPollTimer = setTimeout(tick, 1500);
      else if (b.generation_status !== "pending") {
        msg($("#bannerDesignMsg"), "AI generation finished. Enter your coupon code, then publish.", true);
        loadBannerHistory();
      }
    } catch { /* keep instant preview */ }
  };
  bannerPollTimer = setTimeout(tick, 1200);
}
$("#bannerDesignPreviewBtn")?.addEventListener("click", async (ev) => {
  const f = Object.fromEntries(new FormData($("#bannerDesignForm")));
  const btn = ev.currentTarget;
  btn.disabled = true; btn.textContent = "Designing…";
  try {
    const b = await post("/api/owner/banners/design/preview", {
      prompt: f.prompt, coupon_code: f.coupon_code || undefined,
      per_customer_limit: Number(f.per_customer_limit || 1),
      total_redemption_limit: f.total_redemption_limit ? Number(f.total_redemption_limit) : undefined,
      coupon_rules: collectRules("banner") });
    bannerTemplateId = b.id;
    if (b.coupon_rules) populateRules("banner", b.coupon_rules);
    renderBannerPreview(b);
    $("#bannerDesignPublishBtn").disabled = false;
    msg($("#bannerDesignMsg"),
      `Instant preview ready in ${b.timing_ms ?? "?"}ms.` +
      (b.generation_status === "pending"
        ? " AI image/copy is generating in the background — you can publish now or wait for it."
        : " Enter your coupon code, then publish — it goes live automatically."), true);
    if (b.generation_status === "pending") pollBanner(b.id);
    loadBannerHistory();
  } catch (e) { msg($("#bannerDesignMsg"), e.message, false); }
  finally { btn.disabled = false; btn.textContent = "Design preview"; }
});
$("#bannerDesignForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!bannerTemplateId) {
    msg($("#bannerDesignMsg"), "Design a preview first, then publish.", false);
    return;
  }
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/owner/banners/design/publish",
      { template_id: bannerTemplateId, coupon_code: f.coupon_code,
        coupon_rules: collectRules("banner") });
    msg($("#bannerDesignMsg"), r.message, true);
    loadBannerHistory(); loadDashboard();
  } catch (err) { msg($("#bannerDesignMsg"), err.message, false); }
});

$("#campaignForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  ["inactive_days", "discount_percent", "valid_days"].forEach((k) => f[k] = Number(f[k]));
  f.name = "We miss you at Brew & Bean";
  f.coupon_rules = collectRules("campaign");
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
    <p>${p.terms ? esc(p.terms) : "No offer in prompt"} · Spotlight: ${esc(p.spotlight_dish?.name || p.spotlight)}</p>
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
    themeParsed = await post("/api/owner/theme/preview", {
      prompt: f.prompt,
      spotlight_item_id: f.spotlight_item_id ? Number(f.spotlight_item_id) : undefined });
    if (themeParsed.coupon_rules) populateRules("theme", themeParsed.coupon_rules);
    renderThemePreview(themeParsed);
    msg($("#themeMsg"), "Preview ready. Enter your coupon code to activate.", true);
  } catch (e) { msg($("#themeMsg"), e.message, false); }
});
$("#themeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    f.spotlight_item_id = f.spotlight_item_id ? Number(f.spotlight_item_id) : undefined;
    f.coupon_rules = collectRules("theme");
    const r = await post("/api/owner/theme/activate", f);
    msg($("#themeMsg"), `${r.message} Code ${r.coupon_code} is live on the website.${r.terms ? " " + r.terms : ""}`, true);
    loadThemePanel(); loadThemeList(); loadDashboard();
  } catch (err) { msg($("#themeMsg"), err.message, false); }
});
$("#themeOffBtn").addEventListener("click", async () => {
  try {
    await post("/api/owner/theme/deactivate");
    msg($("#themeMsg"), "Theme turned off. Normal site restored.", true);
    loadThemePanel(); loadThemeList();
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
  f.coupon_rules = collectRules("dead");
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
  loadStaffPanel(); loadSecurityPanel(); loadThemePanel(); loadThemeList(); loadDeadHours(); loadTokenSettings(); loadWhatsappPanel(); loadAiStatus(); loadBannerHistory(); loadPaymentsPanel(); loadMenuManager();
};

async function loadTokenSettings() {
  const form = $("#tokenSettingsForm"); if (!form || staffRole !== "owner") return;
  try {
    const s = await api("/api/owner/settings");
    form.token_small.value = s.token_small_paise / 100;
    form.token_large.value = s.token_large_paise / 100;
    form.token_late_policy.value = s.token_late_policy;
    if (form.welcome_enabled) form.welcome_enabled.checked = !!s.welcome_enabled;
    if (form.welcome_percent && s.welcome_percent != null)
      form.welcome_percent.value = s.welcome_percent;
    if (form.welcome_cap && s.welcome_cap_paise != null)
      form.welcome_cap.value = s.welcome_cap_paise / 100;
  } catch { /* owner only */ }
}
$("#tokenSettingsForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    await post("/api/owner/settings", {
      token_small_paise: Math.round(Number(f.token_small) * 100),
      token_large_paise: Math.round(Number(f.token_large) * 100),
      token_late_policy: f.token_late_policy,
      welcome_enabled: !!e.target.welcome_enabled?.checked,
      welcome_percent: Number(f.welcome_percent || 0),
      welcome_cap_paise: Math.round(Number(f.welcome_cap || 0) * 100) });
    $("#tokenSettingsMsg").textContent = "Token & welcome policy saved.";
    loadPaymentsPanel();
  } catch (err) { $("#tokenSettingsMsg").textContent = err.message; }
});

async function loadWhatsappPanel() {
  const box = $("#whatsappStatus"); if (!box || staffRole !== "owner") return;
  try {
    const r = await api("/api/owner/whatsapp/status");
    const w = r.whatsapp;
    box.innerHTML =
      `<p><strong>${w.twilio_configured ? "Twilio WhatsApp Sandbox connected" : w.cloud_configured ? "WhatsApp Cloud connected" : "Mock mode — nothing really sent"}</strong></p>` +
      `<p class="muted">Provider: ${w.provider}` +
      (w.twilio_from_masked ? ` · Sandbox sender ${w.twilio_from_masked} (recipient must join sandbox + be allowlisted)` : "") +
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

/* ============ Coupon Builder v2 + menu manager + delete liberty ============ */
let menuManagerData = null;
const rulesDirty = {};

function rulesWidgetHtml(scope) {
  const items = (menuManagerData?.items || []);
  const cats = (menuManagerData?.categories || []);
  return `<fieldset class="coupon-rules" data-rules-scope="${scope}">
    <legend>Coupon rules — where it works</legend>
    <div class="row">
      <label>Discount type
        <select data-r="discount_type">
          <option value="percent">Percent %</option>
          <option value="flat">Flat ₹ off</option>
          <option value="full">Full discount (free)</option>
        </select></label>
      <label data-rwrap="percent">Discount % <input data-r="discount_percent" type="number" min="1" max="99" value="10"></label>
      <label data-rwrap="flat" class="hidden">Flat amount ₹ <input data-r="discount_flat_rupees" type="number" min="1" placeholder="100"></label>
      <label>Valid on
        <select data-r="eligible_type">
          <option value="all">All items</option>
          <option value="categories">Selected categories</option>
          <option value="items">Selected dishes</option>
        </select></label>
    </div>
    <div data-rwrap="categories" class="hidden">
      <p class="muted small">Categories</p>
      <div class="item-picker">${cats.map(c =>
        `<label><input type="checkbox" data-r-cat="${esc(c)}"> ${esc(c)}</label>`).join("")}</div>
    </div>
    <div data-rwrap="items" class="hidden">
      <label>Search dishes <input data-r="item_search" placeholder="type to filter…"></label>
      <div class="item-picker" data-r-items>${items.map(m =>
        `<label data-item-name="${esc(m.name.toLowerCase())}"><input type="checkbox" data-r-item="${m.id}"> ${esc(m.name)} <span class="muted">₹${m.price_rupees} · ${esc(m.category)}</span></label>`).join("")}</div>
    </div>
    <div class="row">
      <label>Minimum order ₹ (0 = none) <input data-r="min_order_rupees" type="number" min="0" value="0"></label>
      <label>Maximum discount ₹ upto (blank = no cap) <input data-r="max_discount_rupees" type="number" min="0" placeholder="no cap"></label>
    </div>
    <label class="full-confirm hidden" data-rwrap="full">
      <input type="checkbox" data-r="confirm_full_discount">
      <span>I understand full discount makes eligible items FREE for anyone with this code.</span></label>
    <p class="rules-terms" data-r-terms></p>
  </fieldset>`;
}

function rulesBox(scope) {
  return document.querySelector(`[data-coupon-rules="${scope}"]`);
}
function renderRulesWidgets() {
  document.querySelectorAll("[data-coupon-rules]").forEach((box) => {
    const scope = box.dataset.couponRules;
    if (box.dataset.rendered) return;
    box.innerHTML = rulesWidgetHtml(scope);
    box.dataset.rendered = "1";
    box.addEventListener("input", () => { rulesDirty[scope] = true; syncRulesWidget(scope); });
    box.addEventListener("change", () => { rulesDirty[scope] = true; syncRulesWidget(scope); });
    syncRulesWidget(scope);
  });
  const sel = $("#themeSpotlight");
  if (sel && menuManagerData && sel.options.length <= 1) {
    menuManagerData.items.forEach((m) => {
      const o = document.createElement("option");
      o.value = m.id; o.textContent = `${m.name} — ₹${m.price_rupees}`;
      sel.appendChild(o);
    });
  }
}
function syncRulesWidget(scope) {
  const box = rulesBox(scope); if (!box) return;
  const type = box.querySelector('[data-r="discount_type"]')?.value;
  const elig = box.querySelector('[data-r="eligible_type"]')?.value;
  box.querySelector('[data-rwrap="percent"]')?.classList.toggle("hidden", type !== "percent");
  box.querySelector('[data-rwrap="flat"]')?.classList.toggle("hidden", type !== "flat");
  box.querySelector('[data-rwrap="full"]')?.classList.toggle("hidden", type !== "full");
  box.querySelector('[data-rwrap="categories"]')?.classList.toggle("hidden", elig !== "categories");
  box.querySelector('[data-rwrap="items"]')?.classList.toggle("hidden", elig !== "items");
  const q = (box.querySelector('[data-r="item_search"]')?.value || "").toLowerCase();
  box.querySelectorAll("[data-item-name]").forEach((l) =>
    l.classList.toggle("hidden", q && !l.dataset.itemName.includes(q)));
  const terms = box.querySelector("[data-r-terms]");
  if (terms) terms.textContent = "Customer sees: " + clientTerms(collectRules(scope, true));
  if (scope === "builder") renderSalePreviewCoupon();
}
/* Customer-facing sale-strip preview (admin): mirrors the homepage
   card so the owner sees exactly how visible the offer will be. */
function renderSalePreviewCoupon() {
  const box = $("#salePreviewCoupon");
  if (!box) return;
  const code = ($("#couponBuilderForm")?.elements.coupon_code?.value || "").trim().toUpperCase();
  const r = collectRules("builder", true);
  box.innerHTML = `<div class="sale-rail" style="padding:.4rem 0">
    <article class="sale-card coupon"><div class="sale-card-body">
      <p class="sale-kicker">Coupon · On offer today</p>
      <h3>${esc(clientTerms(r))}</h3>
      <p class="sale-terms">Homepage strip · Offers section · QR menu rail</p>
      <div class="offer-code"><span class="code">${esc(code || "YOURCODE")}</span></div>
    </div></article></div>`;
}
function renderSalePreviewDish(item, offerRupees) {
  const box = $("#salePreviewDish");
  if (!box || !item) return;
  const price = Number(offerRupees);
  if (!price || price >= item.price_rupees) {
    box.innerHTML = `<p class="muted small">Enter an offer price below ₹${item.price_rupees} for ${esc(item.name)} to preview its sale card.</p>`;
    return;
  }
  const save = item.price_rupees - price;
  box.innerHTML = `<div class="sale-rail" style="padding:.4rem 0">
    <article class="sale-card"><div class="sale-card-body">
      <p class="sale-kicker">Dish offer · On offer today</p>
      <h3>${esc(item.name)}</h3>
      <p class="sale-price"><span class="price-strike">₹${item.price_rupees}</span><strong>₹${price}</strong>
        <span class="sale-save">save ₹${save} (${Math.round(save * 100 / item.price_rupees)}%)</span></p>
      <p class="sale-terms">Homepage strip · menu top · QR menu rail · no code needed</p>
    </div></article></div>`;
}
function clientTerms(r) {
  if (!r) return "";
  const head = r.discount_type === "full" ? "Full discount (free)"
    : r.discount_type === "flat" ? `₹${r.discount_flat_rupees || 0} off`
    : `${r.discount_percent || 0}% off`;
  let scope = "all items";
  if (r.eligible_type === "categories")
    scope = (r.eligible_categories || []).join(", ") || "selected categories";
  if (r.eligible_type === "items") {
    const names = (menuManagerData?.items || [])
      .filter(m => (r.eligible_item_ids || []).includes(m.id)).map(m => m.name);
    scope = names.join(", ") || "selected dishes";
  }
  let t = `${head} ${scope}`;
  if (r.min_order_rupees) t += ` · min order ₹${r.min_order_rupees}`;
  if (r.max_discount_rupees) t += ` · up to ₹${r.max_discount_rupees}`;
  return t;
}
function collectRules(scope, always) {
  const box = rulesBox(scope);
  if (!box || !box.dataset.rendered) return undefined;
  if (!always && !rulesDirty[scope]) return undefined;
  const get = (k) => box.querySelector(`[data-r="${k}"]`);
  const r = {
    discount_type: get("discount_type").value,
    discount_percent: Number(get("discount_percent").value || 0),
    discount_flat_rupees: Number(get("discount_flat_rupees").value || 0),
    eligible_type: get("eligible_type").value,
    eligible_categories: [...box.querySelectorAll("[data-r-cat]:checked")]
      .map(x => x.dataset.rCat),
    eligible_item_ids: [...box.querySelectorAll("[data-r-item]:checked")]
      .map(x => Number(x.dataset.rItem)),
    min_order_rupees: Number(get("min_order_rupees").value || 0),
    max_discount_rupees: get("max_discount_rupees").value
      ? Number(get("max_discount_rupees").value) : null,
    confirm_full_discount: !!get("confirm_full_discount")?.checked,
  };
  return r;
}
function populateRules(scope, rules) {
  if (!rules) return;
  renderRulesWidgets();
  const box = rulesBox(scope); if (!box) return;
  const set = (k, v) => { const el = box.querySelector(`[data-r="${k}"]`);
    if (el && v != null) el.value = v; };
  set("discount_type", rules.discount_type);
  set("discount_percent", rules.discount_percent);
  set("discount_flat_rupees",
      rules.discount_value_paise ? rules.discount_value_paise / 100 : "");
  set("eligible_type", rules.eligible_type);
  set("min_order_rupees", (rules.min_order_paise || 0) / 100);
  set("max_discount_rupees",
      rules.max_discount_paise ? rules.max_discount_paise / 100 : "");
  box.querySelectorAll("[data-r-cat]").forEach((x) =>
    x.checked = (rules.eligible_categories || []).includes(x.dataset.rCat));
  box.querySelectorAll("[data-r-item]").forEach((x) =>
    x.checked = (rules.eligible_item_ids || []).includes(Number(x.dataset.rItem)));
  const confirm = box.querySelector('[data-r="confirm_full_discount"]');
  if (confirm) confirm.checked = false;  // owner must re-confirm full discount
  rulesDirty[scope] = true;
  syncRulesWidget(scope);
}

function confirmAction(text) {
  return window.confirm(text);
}

async function loadMenuManager() {
  if (staffRole !== "owner" && staffRole !== "manager") return;
  try {
    menuManagerData = await api("/api/owner/menu-manager");
  } catch { return; }
  renderRulesWidgets();
  renderSalePreviewCoupon();
  const codeInput = $("#couponBuilderForm")?.elements.coupon_code;
  if (codeInput && !codeInput._previewBound) {
    codeInput._previewBound = true;
    codeInput.addEventListener("input", renderSalePreviewCoupon);
  }
  renderCouponList();
  renderMenuManager();
  renderHighlightList();
  renderAuditList();
}
function renderCouponList() {
  const box = $("#couponList"); if (!box || !menuManagerData) return;
  const offers = menuManagerData.offers || [];
  box.innerHTML = offers.length ? `<table><thead><tr><th>Code</th><th>Terms</th>
    <th>Status</th><th>Valid</th><th>Actions</th></tr></thead><tbody>` +
    offers.map((o) => `<tr>
      <td><strong>${esc(o.coupon_code)}</strong></td>
      <td>${esc(o.terms || o.title)}</td>
      <td>${esc(o.live_status || o.status)}</td>
      <td>${esc(o.starts_on)} → ${esc(o.ends_on)}</td>
      <td>${o.status === "deleted" ? '<span class="muted">deleted</span>' : `
        ${o.status === "paused"
          ? `<button class="btn ghost small" data-coupon-resume="${o.id}">Resume</button>`
          : `<button class="btn ghost small" data-coupon-pause="${o.id}">Pause</button>`}
        <button class="btn danger-btn small" data-coupon-delete="${o.id}"
          data-code="${esc(o.coupon_code)}">Delete</button>`}
      </td></tr>`).join("") + "</tbody></table>"
    : '<p class="muted">No coupons yet.</p>';
  box.querySelectorAll("[data-coupon-delete]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirmAction(`Delete coupon ${b.dataset.code}? It stops working at checkout immediately. Past orders/redemptions stay.`)) return;
      try { const r = await post(`/api/owner/coupons/${b.dataset.couponDelete}/delete`);
        msg($("#couponBuilderMsg"), r.message, true); loadMenuManager(); loadDashboard();
      } catch (e) { msg($("#couponBuilderMsg"), e.message, false); }
    }));
  box.querySelectorAll("[data-coupon-pause]").forEach((b) =>
    b.addEventListener("click", async () => {
      try { await post(`/api/owner/coupons/${b.dataset.couponPause}/pause`);
        loadMenuManager(); } catch (e) { msg($("#couponBuilderMsg"), e.message, false); }
    }));
  box.querySelectorAll("[data-coupon-resume]").forEach((b) =>
    b.addEventListener("click", async () => {
      try { await post(`/api/owner/coupons/${b.dataset.couponResume}/resume`);
        loadMenuManager(); } catch (e) { msg($("#couponBuilderMsg"), e.message, false); }
    }));
}
function renderMenuManager() {
  const box = $("#menuManagerList"); if (!box || !menuManagerData) return;
  box.innerHTML = menuManagerData.items.map((m) => `
    <div class="menu-mgr-row">
      <div><strong>${esc(m.name)}</strong>
        ${m.highlighted ? `<span class="badge-pill">${esc(m.highlight_badge || "Highlighted")}</span>` : ""}
        <br><span class="muted">${esc(m.category)} · </span>
        ${m.offer_price_paise
          ? `<span class="strike">₹${m.original_price_rupees}</span> <strong>₹${m.price_rupees}</strong> <span class="muted">dish offer</span>`
          : `<strong>₹${m.price_rupees}</strong>`}
      </div>
      <div class="actions">
        <input type="text" placeholder="Badge text" data-badge-for="${m.id}" value="Owner's pick" style="width:130px">
        <button class="btn ghost small" data-highlight="${m.id}">Highlight</button>
        <input type="number" placeholder="Offer ₹" data-offer-price="${m.id}" min="1">
        <button class="btn ghost small" data-dish-offer="${m.id}">Set dish offer</button>
      </div>
    </div>`).join("");
  box.querySelectorAll("[data-highlight]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.highlight;
      const badge = box.querySelector(`[data-badge-for="${id}"]`)?.value;
      const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      const end = new Date(Date.now() + 6 * 864e5)
        .toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      try {
        const r = await post("/api/owner/highlights", {
          menu_item_id: Number(id), badge_text: badge,
          starts_on: today, ends_on: end });
        msg($("#highlightMsg"),
          `${r.item_name} highlighted (${r.badge_text}) till ${r.ends_on}.`, true);
        loadMenuManager();
      } catch (e) { msg($("#highlightMsg"), e.message, false); }
    }));
  box.querySelectorAll("[data-offer-price]").forEach((inp) =>
    inp.addEventListener("input", () => {
      const item = (menuManagerData?.items || [])
        .find((m) => m.id === Number(inp.dataset.offerPrice));
      renderSalePreviewDish(item, inp.value);
    }));
  box.querySelectorAll("[data-dish-offer]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.dishOffer;
      const price = box.querySelector(`[data-offer-price="${id}"]`)?.value;
      if (!price) { msg($("#highlightMsg"), "Enter an offer price in ₹.", false); return; }
      const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      const end = new Date(Date.now() + 6 * 864e5)
        .toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      try {
        const r = await post("/api/owner/dish-offers", {
          menu_item_id: Number(id), offer_price_rupees: Number(price),
          starts_on: today, ends_on: end });
        msg($("#highlightMsg"),
          `${r.item_name}: ₹${r.original_price_paise / 100} → ₹${r.offer_price_paise / 100} till ${r.ends_on}.`, true);
        loadMenuManager();
      } catch (e) { msg($("#highlightMsg"), e.message, false); }
    }));
}
function renderHighlightList() {
  const box = $("#highlightList"); if (!box || !menuManagerData) return;
  const rows = menuManagerData.highlights || [];
  box.innerHTML = rows.length ? rows.map((h) => `
    <div class="menu-mgr-row"><div><strong>${esc(h.item_name || "")}</strong>
      <span class="badge-pill">${esc(h.badge_text)}</span>
      <span class="muted">${esc(h.starts_on)} → ${esc(h.ends_on)} · ${h.live ? "live" : esc(h.status)}</span></div>
      ${h.status === "active"
        ? `<button class="btn ghost small" data-highlight-off="${h.id}">Turn off</button>` : ""}
    </div>`).join("")
    : '<p class="muted">No highlights yet.</p>';
  box.querySelectorAll("[data-highlight-off]").forEach((b) =>
    b.addEventListener("click", async () => {
      try { await post(`/api/owner/highlights/${b.dataset.highlightOff}/off`);
        loadMenuManager(); } catch (e) { msg($("#highlightMsg"), e.message, false); }
    }));
}
function renderAuditList() {
  const box = $("#ownerAuditList"); if (!box || !menuManagerData) return;
  const rows = menuManagerData.owner_audit || [];
  box.innerHTML = rows.length ? `<table><thead><tr><th>When</th><th>Who</th>
    <th>Action</th><th>What</th></tr></thead><tbody>` +
    rows.map((a) => `<tr><td>${esc(a.created_at)}</td>
      <td>${esc(a.staff_username || "")} (${esc(a.staff_role || "")})</td>
      <td>${esc(a.action)}</td>
      <td>${esc(a.entity_type)}: ${esc(a.entity_label || "")}</td></tr>`).join("")
    + "</tbody></table>"
    : '<p class="muted">No owner actions logged yet.</p>';
}

$("#couponPromptForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const prompt = new FormData(e.target).get("prompt");
  try {
    const p = await post("/api/owner/coupons/parse", { prompt });
    populateRules("builder", p);
    if (p.starts_on) $("#couponBuilderForm").starts_on.value = p.starts_on;
    if (p.ends_on) $("#couponBuilderForm").ends_on.value = p.ends_on;
    msg($("#couponPromptMsg"),
      `Parsed (${p.parser}): ${p.terms}. Edit anything, add YOUR code, publish.` +
      (p.needs_full_discount_confirm
        ? " Full discount — tick the safety confirmation." : ""), true);
  } catch (err) { msg($("#couponPromptMsg"), err.message, false); }
});
$("#couponBuilderForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await post("/api/owner/coupons", {
      coupon_code: f.coupon_code, title: f.title || undefined,
      starts_on: f.starts_on || undefined, ends_on: f.ends_on || undefined,
      per_customer_limit: Number(f.per_customer_limit || 1),
      total_redemption_limit: f.total_redemption_limit
        ? Number(f.total_redemption_limit) : undefined,
      coupon_rules: collectRules("builder", true) });
    msg($("#couponBuilderMsg"),
      `Coupon ${r.coupon_code} live: ${r.terms} (${r.starts_on} → ${r.ends_on}).`, true);
    loadMenuManager(); loadDashboard();
  } catch (err) { msg($("#couponBuilderMsg"), err.message, false); }
});
$("#highlightPromptForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const prompt = new FormData(e.target).get("prompt");
  try {
    const p = await post("/api/owner/highlights/parse", { prompt });
    if (!confirmAction(`Highlight ${p.item_name} (${p.badge_text}) ${p.starts_on} → ${p.ends_on}?`)) return;
    const r = await post("/api/owner/highlights", p);
    msg($("#highlightMsg"),
      `${r.item_name} highlighted (${r.badge_text}) till ${r.ends_on}.`, true);
    loadMenuManager();
  } catch (err) { msg($("#highlightMsg"), err.message, false); }
});

async function loadThemeList() {
  const box = $("#themeList"); if (!box) return;
  try {
    const { themes } = await api("/api/owner/themes");
    box.innerHTML = themes.length ? themes.map((t) => `
      <div class="menu-mgr-row"><div><strong>${esc(t.label)}</strong>
        <span class="muted">${esc(t.starts_on)} → ${esc(t.ends_on)} · ${esc(t.status)} · code ${esc(t.coupon_code || "")}</span></div>
        <div class="actions">
        ${t.status === "active"
          ? `<button class="btn ghost small" data-theme-pause="${t.id}">Pause</button>`
          : t.status !== "deleted"
            ? `<button class="btn ghost small" data-theme-resume="${t.id}">Resume</button>` : ""}
        ${t.status !== "deleted"
          ? `<button class="btn danger-btn small" data-theme-delete="${t.id}" data-label="${esc(t.label)}">Delete</button>`
          : '<span class="muted">deleted</span>'}
        </div></div>`).join("")
      : '<p class="muted">No themes yet.</p>';
    box.querySelectorAll("[data-theme-delete]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirmAction(`Delete ${b.dataset.label} theme? If active, the website reverts to normal immediately.`)) return;
        try { const r = await post(`/api/owner/themes/${b.dataset.themeDelete}/delete`);
          msg($("#themeMsg"), r.message, true);
          loadThemeList(); loadThemePanel(); loadMenuManager();
        } catch (e) { msg($("#themeMsg"), e.message, false); }
      }));
    box.querySelectorAll("[data-theme-pause]").forEach((b) =>
      b.addEventListener("click", async () => {
        try { await post(`/api/owner/themes/${b.dataset.themePause}/pause`);
          loadThemeList(); loadThemePanel(); } catch (e) { msg($("#themeMsg"), e.message, false); }
      }));
    box.querySelectorAll("[data-theme-resume]").forEach((b) =>
      b.addEventListener("click", async () => {
        try { await post(`/api/owner/themes/${b.dataset.themeResume}/resume`);
          loadThemeList(); loadThemePanel(); } catch (e) { msg($("#themeMsg"), e.message, false); }
      }));
  } catch { /* owner/manager only */ }
}

async function loadSecurityPanel() {
  if (staffRole !== "owner") return;
  try {
    const s = await api("/api/owner/security");
    $("#securityAlert").innerHTML = s.alert
      ? `<p class="form-msg err" role="alert">⚠ Login alert: ${s.failures_last_hour} failed attempts in the last hour${s.lockouts_last_hour ? `, ${s.lockouts_last_hour} lockout(s)` : ""}. Check the audit below.</p>`
      : "";
    const locks = (s.active_lockouts || []).map((l) =>
      `<tr><td>${esc(l.username)}</td><td>${esc(l.ip)}</td><td>${Math.ceil(l.retry_after_seconds / 60)} min left</td></tr>`).join("");
    const rows = (s.recent || []).slice(0, 20).map((r) =>
      `<tr><td>${esc(r.created_at)}</td><td>${esc(r.username)}</td><td>${esc(r.ip)}</td><td>${esc(r.event)}</td><td>${esc(r.detail || "")}</td></tr>`).join("");
    $("#securityPanel").innerHTML = `
      <p class="muted">Failed attempts last hour: <strong>${s.failures_last_hour}</strong> · Lockouts last hour: <strong>${s.lockouts_last_hour}</strong></p>
      ${locks ? `<h4>Active lockouts</h4><div class="table-wrap"><table><thead><tr><th>User</th><th>IP</th><th>Locked</th></tr></thead><tbody>${locks}</tbody></table></div>` : ""}
      <h4>Login audit</h4>
      <div class="table-wrap"><table><thead><tr><th>When</th><th>User</th><th>IP</th><th>Event</th><th>Detail</th></tr></thead><tbody>${rows || '<tr><td colspan="5">No login events yet.</td></tr>'}</tbody></table></div>`;
  } catch (e) { $("#securityPanel").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
$("#changePasswordForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    await post("/api/staff/change-password", f);
    msg($("#changePasswordMsg"), "Password changed. Other sessions signed out.", true);
    e.target.reset(); loadSecurityPanel();
  } catch (err) { msg($("#changePasswordMsg"), err.message, false); }
});
