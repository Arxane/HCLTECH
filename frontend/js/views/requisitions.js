// Requisition list and detail (lines, approval chain, generated POs).
import { get } from "../api.js";
import { badge, esc, money, table } from "../ui.js";

export async function render(el) {
  const reqs = await get("/api/requisitions");
  el.innerHTML = `
    <h2>Requisitions</h2>
    <div class="card">${table(reqs, [
      { label: "Number", value: r => `<a href="#" data-id="${r.id}">${esc(r.number)}</a>` },
      { label: "Buyer", value: r => esc(r.buyer_name) },
      { label: "Cost center", value: r => esc(r.cost_center) },
      { label: "Required by", value: r => esc(r.required_date) },
      { label: "Total", value: r => money(r.total), num: true },
      { label: "Status", value: r => badge(r.status) + (r.current_level ? ` <span class="muted small">level ${r.current_level}</span>` : "") },
    ])}</div>
    <div id="detail"></div>`;

  el.onclick = async (e) => {
    const id = e.target.dataset.id;
    if (!id) return;
    e.preventDefault();
    el.querySelector("#detail").innerHTML = detail(await get(`/api/requisitions/${id}`));
  };
}

export function detail(r) {
  return `<div class="card">
    <h3>${esc(r.number)} ${badge(r.status)}</h3>
    <p>${esc(r.justification)}<br><span class="muted">Deliver to ${esc(r.delivery_location)} by ${esc(r.required_date)}
      · cost center ${esc(r.cost_center)}</span></p>
    ${table(r.lines, [
      { label: "Product", value: l => esc(l.name) },
      { label: "Qty", value: l => esc(l.quantity), num: true },
      { label: "Unit price", value: l => money(l.unit_price), num: true },
      { label: "Subtotal", value: l => money(l.line_subtotal), num: true },
      { label: "GST", value: l => money(l.line_gst), num: true },
    ])}
    <p class="num"><strong>Total ${money(r.total)}</strong></p>
    <h3>Approval chain</h3>
    ${table(r.approvals, [
      { label: "Level", value: a => esc(a.level) },
      { label: "Role", value: a => esc(a.role) },
      { label: "Status", value: a => badge(a.status) },
      { label: "By", value: a => esc(a.decided_by_name || "") },
      { label: "Comment", value: a => esc(a.comment || "") },
    ], "No approval needed.")}
    ${r.purchase_orders.length ? `<h3>Purchase orders</h3>` + table(r.purchase_orders, [
      { label: "PO", value: p => esc(p.number) }, { label: "Status", value: p => badge(p.status) },
      { label: "Total", value: p => money(p.total), num: true }]) : ""}
  </div>`;
}
