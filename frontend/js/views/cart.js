// Cart (prices/GST computed by backend) and requisition creation.
import { del, get, newIdempotencyKey, post } from "../api.js";
import { action, esc, formData, money, table, toast } from "../ui.js";

export async function render(el) {
  const [cart, budgets] = await Promise.all([get("/api/cart"), get("/api/budgets")]);
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  el.innerHTML = `
    <h2>Cart</h2>
    <div class="card">
      ${table(cart.lines, [
        { label: "Product", value: l => esc(l.name) },
        { label: "Qty", value: l => esc(l.quantity), num: true },
        { label: "Unit price", value: l => money(l.unit_price), num: true },
        { label: "Subtotal", value: l => money(l.line_subtotal), num: true },
        { label: "GST", value: l => `${money(l.line_gst)} <span class="muted small">(${esc(l.gst_rate)}%)</span>`, num: true },
        { label: "Total", value: l => money(l.line_total), num: true },
        { label: "Stock", value: l => l.in_stock ? `<span class="ok">in stock</span>` : `<span class="warn">only ${esc(l.stock_qty)}</span>` },
        { label: "", value: l => `<button class="secondary" data-remove="${l.product_id}">Remove</button>` },
      ], "Your cart is empty. Add products from the catalogue or the buying assistant.")}
      <p class="num"><strong>Subtotal ${money(cart.subtotal)} · GST ${money(cart.gst_total)} · Total ${money(cart.total)}</strong></p>
    </div>
    ${cart.lines.length ? `
    <form class="card" id="req-form">
      <h3>Create requisition</h3>
      <div class="grid">
        <label>Cost center
          <select name="cost_center" required>${budgets.budgets.map(b =>
            `<option value="${esc(b.cost_center)}">${esc(b.cost_center)} — available ${money(b.available)}</option>`).join("")}</select></label>
        <label>Delivery location <input name="delivery_location" required></label>
        <label>Required delivery date <input name="required_date" type="date" min="${tomorrow}" required></label>
      </div>
      <label>Justification <textarea name="justification" rows="2" required minlength="5"></textarea></label>
      <button type="submit">Submit requisition</button>
    </form>` : ""}`;

  el.onclick = (e) => {
    const id = e.target.dataset.remove;
    if (id) action(e.target, async () => { await del(`/api/cart/items/${id}`); render(el); });
  };
  const form = el.querySelector("#req-form");
  if (form) {
    const key = newIdempotencyKey();         // double-click / retry cannot create two requisitions
    form.onsubmit = (e) => {
      e.preventDefault();
      action(e.submitter, async () => {
        const req = await post("/api/requisitions", formData(form), { idempotencyKey: key });
        toast(`Requisition ${req.number} submitted for approval.`);
        location.hash = "requisitions";
      });
    };
  }
}
