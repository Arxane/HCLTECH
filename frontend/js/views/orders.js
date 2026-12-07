// Purchase orders, receipts, backorders and GRN entry.
import { get, post } from "../api.js";
import { action, badge, esc, money, table, toast } from "../ui.js";

export async function render(el, user) {
  const pos = await get("/api/purchase-orders");
  el.innerHTML = `
    <h2>Purchase orders</h2>
    <div class="card">${table(pos, [
      { label: "PO", value: p => `<a href="#" data-id="${p.id}">${esc(p.number)}</a>` },
      { label: "Requisition", value: p => esc(p.requisition_number) },
      { label: "Supplier", value: p => esc(p.supplier_name) },
      { label: "Expected", value: p => esc(p.expected_date) },
      { label: "Total", value: p => money(p.total), num: true },
      { label: "Status", value: p => badge(p.status) },
    ], "No purchase orders yet. They are generated when a requisition is fully approved.")}</div>
    <div id="detail"></div>`;

  el.onclick = async (e) => {
    if (!e.target.dataset.id) return;
    e.preventDefault();
    showPo(el.querySelector("#detail"), Number(e.target.dataset.id), user);
  };
}

async function showPo(box, id, user) {
  const po = await get(`/api/purchase-orders/${id}`);
  const canReceive = ["buyer", "procurement_manager"].includes(user.role) && po.status !== "RECEIVED";
  box.innerHTML = `<div class="card">
    <h3>${esc(po.number)} · ${esc(po.supplier_name)} ${badge(po.status)}</h3>
    <form id="grn">
    ${table(po.lines, [
      { label: "Product", value: l => esc(l.name) },
      { label: "Ordered", value: l => esc(l.quantity), num: true },
      { label: "Unit price", value: l => money(l.unit_price), num: true },
      { label: "Received", value: l => esc(l.received), num: true },
      { label: "Damaged", value: l => esc(l.damaged), num: true },
      { label: "Accepted", value: l => esc(l.accepted), num: true },
      { label: "Backorder", value: l => l.backorder ? `<span class="warn">${l.backorder}</span>` : "0", num: true },
      ...(canReceive ? [
        { label: "Receive now", value: l => `<input class="qty" type="number" min="0" value="0" data-rec="${l.id}">` },
        { label: "of which damaged", value: l => `<input class="qty" type="number" min="0" value="0" data-dmg="${l.id}">` },
      ] : []),
    ])}
    ${canReceive ? `<label>Notes <input name="notes"></label><button type="submit">Record goods receipt (GRN)</button>` : ""}
    </form>
    <h3>Goods receipts</h3>
    ${table(po.grns, [
      { label: "GRN", value: g => esc(g.number) }, { label: "Received by", value: g => esc(g.received_by_name) },
      { label: "At (UTC)", value: g => esc(g.received_at) }, { label: "Notes", value: g => esc(g.notes || "") }])}
  </div>`;

  const form = box.querySelector("#grn");
  form.onsubmit = (e) => {
    e.preventDefault();
    const lines = po.lines.map(l => ({
      po_line_id: l.id,
      received_qty: Number(form.querySelector(`[data-rec="${l.id}"]`).value),
      damaged_qty: Number(form.querySelector(`[data-dmg="${l.id}"]`).value),
    })).filter(l => l.received_qty > 0);
    if (!lines.length) return toast("Enter a received quantity", true);
    action(e.submitter, async () => {
      await post(`/api/purchase-orders/${id}/grn`, { lines, notes: form.notes.value });
      toast("Goods receipt recorded.");
      showPo(box, id, user);
    });
  };
}
