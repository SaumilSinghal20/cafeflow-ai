/* /counter — cash-pending orders, mark received, receipt, today's cash. */
initThemeToggle();

let lastData = null;

async function loadBoard() {
  lastData = await api("/api/counter/orders");
  render(lastData);
}

function render(d) {
  $("#statRow").innerHTML = `
    <div class="stat"><span>Cash collected today</span>
      <strong>${rupees(d.cash_collected_today_paise)}</strong></div>
    <div class="stat"><span>Waiting for payment</span>
      <strong>${d.cash_pending_orders.length} order${d.cash_pending_orders.length === 1 ? "" : "s"}</strong></div>
    <div class="stat"><span>Amount pending</span>
      <strong>${rupees(d.cash_pending_paise)}</strong></div>`;

  if (!d.cash_pending_orders.length) {
    $("#pendingGrid").innerHTML = `<div class="empty-state" style="grid-column:1/-1">
      <strong>Nothing pending.</strong>Pay-at-counter orders will land here.</div>`;
    return;
  }
  $("#pendingGrid").innerHTML = d.cash_pending_orders.map((o) => `
    <article class="kds-card">
      <div class="kds-top">
        <div>
          <p class="kds-table">${esc(o.table_label)}</p>
          <span class="pay-badge cash">CASH PENDING</span>
        </div>
        <div class="kds-meta">
          <p class="age">${rupees(o.total_paise)}</p>
          <p>Order #${o.id} · ${esc(o.status)} · ${ageLabel(o.placed_at)}</p>
        </div>
      </div>
      <ul class="kds-items">
        ${o.items.map((i) => `<li><span class="q">${i.qty}×</span><span>${esc(i.name)}</span></li>`).join("")}
      </ul>
      <div class="kds-actions">
        <button type="button" class="btn" data-cash="${o.id}">Cash received</button>
        <button type="button" class="btn ghost" data-receipt="${o.id}">Receipt</button>
      </div>
    </article>`).join("");

  document.querySelectorAll("[data-cash]").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        const order = await post(`/api/counter/orders/${b.dataset.cash}/cash`);
        $("#counterMsg").textContent =
          `Order #${order.id} marked paid — ${rupees(order.total_paise)} cash received.`;
        $("#counterMsg").className = "form-msg ok";
        showReceipt(order, true);
        await loadBoard();
      } catch (e) {
        $("#counterMsg").textContent = e.message;
        $("#counterMsg").className = "form-msg err";
        b.disabled = false;
      }
    }));
  document.querySelectorAll("[data-receipt]").forEach((b) =>
    b.addEventListener("click", () => {
      const order = lastData.cash_pending_orders.find((o) => o.id === +b.dataset.receipt);
      if (order) showReceipt(order, false);
    }));
}

function showReceipt(o, paid) {
  $("#receiptBox").innerHTML = `
    <div class="receipt" id="receipt">
      <h3>Brew &amp; Bean</h3>
      <p class="center">Fatehabad Road, Tajganj, Agra<br>
      Table ${esc(o.table_label)} · Order #${o.id}<br>
      ${new Date(o.placed_at).toLocaleString("en-IN")}</p>
      <div class="rule"></div>
      <table>
        ${o.items.map((i) => `<tr><td>${i.qty} × ${esc(i.name)}</td>
          <td>${rupees(i.price_paise * i.qty)}</td></tr>`).join("")}
        <tr><td>Subtotal</td><td>${rupees(o.subtotal_paise)}</td></tr>
        ${o.discount_paise ? `<tr><td>Coupon ${esc(o.coupon_code || "")}</td><td>−${rupees(o.discount_paise)}</td></tr>` : ""}
        <tr><td>GST</td><td>${rupees(o.gst_paise)}</td></tr>
        <tr><td><strong>Total</strong></td><td><strong>${rupees(o.total_paise)}</strong></td></tr>
      </table>
      <div class="rule"></div>
      <p class="center">${paid || o.payment_status === "paid"
        ? "Paid — thank you. See you at your table again."
        : "Pay at the counter. Thank you."}<br>
      <small>Demo receipt — Brew &amp; Bean is a fictional cafe.</small></p>
    </div>
    <p style="text-align:center"><button class="btn ghost small" type="button"
      onclick="window.print()">Print receipt</button></p>`;
  $("#receiptBox").scrollIntoView({ behavior: "smooth", block: "center" });
}

const tryLoad = staffGate(loadBoard);
tryLoad().catch(() => {});
setInterval(() => {
  if (!$("#board").classList.contains("hidden")) loadBoard().catch(() => {});
}, 6000);
