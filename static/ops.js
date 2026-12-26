/* Shared helpers for /order, /kitchen, /counter (CafeFlow AI Phase B3). */
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const PX = (id, w = 800) =>
  `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=${w}`;
const rupees = (paise) => "₹" + (paise / 100).toLocaleString("en-IN",
  { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });

async function api(path, opts = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 8000);
  let r;
  try {
    r = await fetch(path, { headers: { "Content-Type": "application/json" },
                            signal: ctrl.signal, ...opts });
  } catch (e) {
    throw new Error(e.name === "AbortError"
      ? "Server is waking up — please retry in a moment."
      : "Could not reach the cafe server. Please retry.");
  } finally { clearTimeout(timer); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(data.error || `Request failed (${r.status})`);
    e.status = r.status;
    e.data = data;
    throw e;
  }
  return data;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });

function initThemeToggle() {
  const btn = $("#themeToggle");
  if (!btn) return;
  const sync = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    btn.setAttribute("aria-pressed", String(dark));
    btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
  };
  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("cafeflow-theme", next); } catch (e) { /* private mode */ }
    sync();
  });
  sync();
}

/* Staff pages (B4 roles): 401/403 shows the staff login card. Kitchen
   role opens /kitchen, cashier opens /counter, manager/owner open both. */
function staffGate(onReady) {
  const board = $("#board"), login = $("#loginWrap");
  async function tryLoad() {
    try {
      await onReady();
      login.classList.add("hidden");
      board.classList.remove("hidden");
      return true;
    } catch (e) {
      if (e.status === 401 || e.status === 403) {
        if (e.status === 403) {
          const m = $("#loginMsg");
          if (m) { m.textContent = e.message + " Log in with the right staff role."; m.className = "form-msg err"; }
        }
        board.classList.add("hidden");
        login.classList.remove("hidden");
        return false;
      }
      throw e;
    }
  }
  $("#loginForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const msgEl = $("#loginMsg");
    try {
      await post("/api/staff/login",
        { username: f.get("username"), password: f.get("password") });
      msgEl.textContent = "";
      await tryLoad();
    } catch (e) {
      msgEl.textContent = e.message;
      msgEl.className = "form-msg err";
    }
  });
  return tryLoad;
}

function ageMinutes(iso) {
  return Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
}
function ageLabel(iso) {
  const m = ageMinutes(iso);
  return m < 1 ? "just now" : m === 1 ? "1 min" : `${m} min`;
}
