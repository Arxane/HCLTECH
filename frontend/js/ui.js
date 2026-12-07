// Small DOM helpers shared by all views.

// Escape every server value before putting it in HTML (XSS protection).
export function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const inr = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const money = (v) => (v === null || v === undefined ? "—" : "₹" + inr.format(Number(v)));  // display only
export const badge = (s) => `<span class="badge ${esc(s)}">${esc(s)}</span>`;

export function toast(message, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = message;
  t.className = "toast" + (isError ? " error" : "");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 4500);
}

// Run an async action from a button; shows errors as a toast and disables the button meanwhile.
export async function action(button, fn) {
  if (button) button.disabled = true;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { if (button) button.disabled = false; }
}

// table(rows, [{label, value: row => html, num: bool}])
export function table(rows, cols, empty = "Nothing here yet.") {
  if (!rows.length) return `<p class="muted">${empty}</p>`;
  const head = cols.map(c => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("");
  const body = rows.map(r => `<tr>${cols.map(c => `<td class="${c.num ? "num" : ""}">${c.value(r)}</td>`).join("")}</tr>`).join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

export const formData = (form) => Object.fromEntries(new FormData(form).entries());
