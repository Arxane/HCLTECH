// Supplier invoices: entry, three-way match result, re-match and sandbox payment.
import { get, newIdempotencyKey, post } from "../api.js";
import { action, badge, esc, money, table, toast } from "../ui.js";

export async function render(el, user) {
  const isFinance = user.role === "finance";
  const [invoices, pos] = await Promise.all([get("/api/invoices"), get("/api/purchase-orders")]);
  el.innerHTML = `
    <h2>Invoices & payments</h2>
    ${isFinance ? `<form class="card" id="inv-form">
      <h3>Record supplier invoice</h3>
      <div class="grid">
        <label>Purchase order <select name="po_id" required><option value="">Select…</option>
          ${pos.map(p => `<option value="${p.id}">${esc(p.number)} — ${esc(p.supplier_name)}</option>`).join("")}</select></label>
        <label>Supplier invoice no. <input name="supplier_invoice_no" required></label>
        <label>Invoice date <input name="invoice_date" type="date" required></label>
      </div>
      <div id="inv-lines"></div>
      <button type="submit">Save & run three-way match</button>
    </form>` : ""}
    <div class="card">${table(invoices, [
      { label: "Invoice", value: i => esc(i.supplier_invoice_no) },
      { label: "PO", value: i => esc(i.po_number) },
      { label: "Date", value: i => esc(i.invoice_date) },
      { label: "Total", value: i => money(i.total), num: true },
      { label: "Status", value: i => badge(i.status) },
      { label: "Three-way match", value: matchSummary },
      { label: "", value: i => !isFinance ? "" :
          i.status === "ON_HOLD" ? `<button class="secondary" data-match="${i.id}">Re-match</button>` :
          i.status === "MATCHED" ? `<button class="ok" data-pay="${i.id}">Pay (sandbox)</button>` : "" },
    ], "No invoices recorded.")}</div>`;

  if (isFinance) setupForm(el, user);

  const payKeys = {};
  el.onclick = (e) => {
    const { match, pay } = e.target.dataset;
    if (match) action(e.target, async () => { await post(`/api/invoices/${match}/match`); render(el, user); });
    if (pay) {
      payKeys[pay] ??= newIdempotencyKey();      // same key on retry -> paid only once
      action(e.target, async () => {
        const res = await post(`/api/invoices/${pay}/pay`, {}, { idempotencyKey: payKeys[pay] });
        toast(`Paid ${money(res.amount)} · ref ${res.reference}`);
        render(el, user);
      });
    }
  };
}

function matchSummary(i) {
  const m = i.match_result;
  if (!m.lines) return "";
  const issues = m.lines.flatMap(l => l.issues.map(x => `${esc(l.product)}: ${esc(x)}`));
  return issues.length ? `<span class="bad small">${issues.join("<br>")}</span>`
                       : `<span class="ok small">PO, GRN and invoice agree (tolerance ${esc(m.tolerance_pct)}%)</span>`;
}

function setupForm(el, user) {
  const form = el.querySelector("#inv-form");
  const linesBox = el.querySelector("#inv-lines");
  let po = null;
  const key = newIdempotencyKey();
  form.po_id.onchange = async () => {
    po = form.po_id.value ? await get(`/api/purchase-orders/${form.po_id.value}`) : null;
    linesBox.innerHTML = po ? table(po.lines, [
      { label: "Product", value: l => esc(l.name) },
      { label: "PO price", value: l => money(l.unit_price), num: true },
      { label: "Accepted (GRN)", value: l => esc(l.accepted), num: true },
      { label: "Invoiced qty", value: l => `<input class="qty" type="number" min="0" value="${l.accepted}" data-q="${l.id}">` },
      { label: "Invoiced unit price", value: l => `<input type="number" step="0.01" min="0" value="${l.unit_price}" data-p="${l.id}">` },
    ]) : "";
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    if (!po) return;
    const body = {
      po_id: po.id, supplier_invoice_no: form.supplier_invoice_no.value, invoice_date: form.invoice_date.value,
      lines: po.lines.map(l => ({ po_line_id: l.id, quantity: Number(form.querySelector(`[data-q="${l.id}"]`).value),
                                  unit_price: form.querySelector(`[data-p="${l.id}"]`).value })),
    };
    action(e.submitter, async () => {
      const inv = await post("/api/invoices", body, { idempotencyKey: key });
      toast(`Invoice saved: ${inv.status}`);
      render(el, user);
    });
  };
}
