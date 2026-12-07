// Company-specific contract catalogue: specs, tiered prices, stock, lead time, add to cart.
import { get, post } from "../api.js";
import { action, esc, money, table, toast } from "../ui.js";

export async function render(el, user) {
  const canBuy = ["buyer", "procurement_manager"].includes(user.role);
  el.innerHTML = `
    <h2>Contract catalogue</h2>
    <div class="card row">
      <input id="q" placeholder="Search name, specs, SKU…">
      <select id="cat"><option value="">All categories</option><option>IT</option>
        <option>Office Supplies</option><option>Facilities</option></select>
      <button id="search">Search</button>
    </div>
    <div id="results"></div>`;

  const load = async () => {
    const q = encodeURIComponent(el.querySelector("#q").value);
    const cat = encodeURIComponent(el.querySelector("#cat").value);
    const products = await get(`/api/catalogue?q=${q}&category=${cat}`);
    el.querySelector("#results").innerHTML = table(products, [
      { label: "Product", value: p => `<strong>${esc(p.name)}</strong><br><span class="muted small">${esc(p.sku)} · ${esc(p.supplier_name)}</span>` },
      { label: "Specifications", value: p => Object.entries(p.specs).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join("<br>") },
      { label: "Contract price (excl. GST)", value: p => p.tiers.map(t => `${t.min_qty}+ : ${money(t.unit_price)}`).join("<br>") },
      { label: "GST", value: p => `${esc(p.gst_rate)}%` },
      { label: "Stock", value: p => esc(p.stock_qty), num: true },
      { label: "Lead time", value: p => `${esc(p.lead_time_days)} days` },
      { label: "", value: p => canBuy ? `<input class="qty" type="number" min="1" value="1" data-qty="${p.id}">
                                         <button data-add="${p.id}">Add</button>` : "" },
    ], "No contract products match.");
  };

  el.querySelector("#search").onclick = load;
  el.querySelector("#results").onclick = (e) => {
    const id = e.target.dataset.add;
    if (!id) return;
    const quantity = Number(el.querySelector(`[data-qty="${id}"]`).value);
    action(e.target, async () => {
      const cart = await post("/api/cart/items", { product_id: Number(id), quantity });
      toast(`Added. Cart total ${money(cart.total)} (incl. GST)`);
    });
  };
  await load();
}
