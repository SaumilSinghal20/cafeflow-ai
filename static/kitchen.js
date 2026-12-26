/* /kitchen — KDS board. Polls every 4s, beeps on new orders (mutable). */
initThemeToggle();

let soundOn = true;
let seenOrderIds = null;   // null until first load (no beep for existing queue)
let audioCtx = null;

$("#soundToggle").addEventListener("click", (ev) => {
  soundOn = !soundOn;
  ev.target.textContent = soundOn ? "Sound on" : "Sound off";
  ev.target.setAttribute("aria-pressed", String(soundOn));
  if (soundOn) beep();
});

function beep() {
  if (!soundOn) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t = audioCtx.currentTime;
    [880, 1174].forEach((freq, i) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.12, t + i * 0.16);
      gain.gain.exponentialRampToValueAtTime(0.001, t + i * 0.16 + 0.15);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(t + i * 0.16); osc.stop(t + i * 0.16 + 0.16);
    });
  } catch (e) { /* audio blocked until first tap — fine */ }
}

const NEXT = {
  placed:    [{ action: "accept", label: "Accept" },
              { action: "cancel", label: "Cancel", danger: true }],
  accepted:  [{ action: "preparing", label: "Start preparing" }],
  preparing: [{ action: "ready", label: "Ready" }],
  ready:     [{ action: "served", label: "Served" }],
};

async function loadBoard() {
  const [queue, service] = await Promise.all([
    api("/api/kitchen/orders"),
    api("/api/kitchen/service-requests"),
  ]);
  renderService(service.requests);
  renderUpcoming(queue.upcoming_preorders || []);
  renderQueue(queue.orders);
  const upcoming = (queue.upcoming_preorders || []).length;
  $("#queueMeta").textContent =
    `${queue.count} open order${queue.count === 1 ? "" : "s"}` +
    (upcoming ? ` · ${upcoming} pre-order${upcoming === 1 ? "" : "s"} upcoming` : "") +
    ` · updates every 4 seconds`;
}

function renderService(requests) {
  $("#serviceStrip").innerHTML = requests.map((r) => `
    <span class="service-chip">Table ${esc(r.table_label)} — ${esc(r.label)}
      <small>(${ageLabel(r.created_at)})</small>
      <button type="button" data-resolve="${r.id}">Done</button></span>`).join("");
  document.querySelectorAll("[data-resolve]").forEach((b) =>
    b.addEventListener("click", async () => {
      await post(`/api/kitchen/service-requests/${b.dataset.resolve}/resolve`);
      loadBoard().catch(() => {});
    }));
}

/* Scheduled pre-orders (food paid at reservation checkout; no table charge,
   food payment confirms the seat and is non-refundable). Fire sends one into
   the live queue via the same action endpoint as the other KDS buttons. */
function scheduledLabel(raw) {
  if (!raw) return "Time not set";
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(raw) ? raw : raw + "+05:30");
  if (isNaN(d)) return raw;
  return d.toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short",
    hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
}
function renderUpcoming(preorders) {
  const box = $("#upcomingPreorders");
  if (!box) return;
  if (!preorders.length) {
    box.innerHTML = `<p class="muted" style="grid-column:1/-1">No upcoming pre-orders.</p>`;
    return;
  }
  box.innerHTML = preorders.map((o) => {
    const id = o.id ?? o.order_id ?? o.reservation_id;
    return `
    <article class="kds-card preorder-card">
      <div class="kds-top">
        <div>
          <p class="kds-table">${esc(o.table_label || o.table_code || "—")}</p>
          <span class="pay-badge paid">PRE-ORDER · FOOD PAID</span>
        </div>
        <div class="kds-meta">
          <p class="age">${esc(scheduledLabel(o.scheduled_for))}</p>
          ${o.customer_name ? `<p>${esc(o.customer_name)}</p>` : ""}
          ${o.confirmation_code ? `<p>${esc(o.confirmation_code)}</p>` : ""}
        </div>
      </div>
      <ul class="kds-items">
        ${(o.items || []).map((i) => `<li><span class="q">${i.qty}×</span>
          <span>${esc(i.name)}${i.notes ? `<span class="note">${esc(i.notes)}</span>` : ""}</span></li>`).join("")}
      </ul>
      <p class="muted small">Food payment is non-refundable.</p>
      <div class="kds-actions">
        <button type="button" class="btn" data-fire="${id}">Fire</button>
      </div>
    </article>`;
  }).join("");
  document.querySelectorAll("[data-fire]").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true; b.textContent = "Firing…";
      try {
        await post(`/api/kitchen/orders/${b.dataset.fire}/fire`);
        $("#kdsMsg").textContent = "";
        await loadBoard();
      } catch (e) {
        $("#kdsMsg").textContent = e.message;
        $("#kdsMsg").className = "form-msg err";
        b.disabled = false; b.textContent = "Fire";
      }
    }));
}

function renderQueue(orders) {
  const ids = new Set(orders.map((o) => o.id));
  const fresh = seenOrderIds === null ? new Set()
    : new Set([...ids].filter((id) => !seenOrderIds.has(id)));
  if (fresh.size) beep();
  seenOrderIds = ids;

  if (!orders.length) {
    $("#kdsGrid").innerHTML = `<div class="empty-state" style="grid-column:1/-1">
      <strong>All quiet.</strong>No open orders. New QR orders will appear here with a beep.</div>`;
    return;
  }
  $("#kdsGrid").innerHTML = orders.map((o) => {
    const age = ageMinutes(o.placed_at);
    const late = age >= 15 && o.status !== "ready";
    return `
    <article class="kds-card ${late ? "late" : ""} ${fresh.has(o.id) ? "new-flash" : ""}">
      <div class="kds-top">
        <div>
          <p class="kds-table">${esc(o.table_label)}</p>
          <span class="pay-badge ${o.payment_status === "paid" ? "paid" : "cash"}">
            ${o.payment_status === "paid" ? "PAID ONLINE" : "CASH PENDING"}</span>
        </div>
        <div class="kds-meta">
          <p class="age ${late ? "late" : ""}">${ageLabel(o.placed_at)}</p>
          <p>Order #${o.id} · ${esc(o.status)}</p>
          <p>${rupees(o.total_paise)}</p>
        </div>
      </div>
      <ul class="kds-items">
        ${o.items.map((i) => `<li><span class="q">${i.qty}×</span>
          <span>${esc(i.name)}${i.notes ? `<span class="note">${esc(i.notes)}</span>` : ""}</span></li>`).join("")}
      </ul>
      <div class="kds-actions">
        ${(NEXT[o.status] || []).map((a) => `
          <button type="button" class="btn ${a.danger ? "danger-ghost" : ""}"
                  data-order="${o.id}" data-action="${a.action}">${a.label}</button>`).join("")}
      </div>
    </article>`;
  }).join("");

  document.querySelectorAll("[data-action]").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await post(`/api/kitchen/orders/${b.dataset.order}/${b.dataset.action}`);
        $("#kdsMsg").textContent = "";
        await loadBoard();
      } catch (e) {
        $("#kdsMsg").textContent = e.message;
        $("#kdsMsg").className = "form-msg err";
        b.disabled = false;
      }
    }));
}

const tryLoad = staffGate(loadBoard);
tryLoad().catch(() => {});
setInterval(() => {
  if (!$("#board").classList.contains("hidden")) loadBoard().catch(() => {});
}, 4000);
