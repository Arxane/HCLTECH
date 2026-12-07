// Administration: users (admin), approval matrix (admin), contract prices and inventory (admin / procurement manager).
import { get, patch, post, put } from "../api.js";
import { action, esc, formData, money, table, toast } from "../ui.js";

export async function render(el, user) {
  const isAdmin = user.role === "admin";
  const [users, matrix, products, inventory] = await Promise.all([
    isAdmin ? get("/api/users") : [], get("/api/approval-matrix"), get("/api/products"), get("/api/inventory")]);
  const productOptions = products.map(p => `<option value="${p.id}">${esc(p.name)} (${esc(p.sku)})</option>`).join("");

  el.innerHTML = `
    <h2>Administration</h2>
    ${isAdmin ? `<div class="card"><h3>Users</h3>
      ${table(users, [
        { label: "Name", value: u => esc(u.name) }, { label: "Email", value: u => esc(u.email) },
        { label: "Role", value: u => esc(u.role) }, { label: "Active", value: u => u.is_active ? "yes" : "no" },
        { label: "", value: u => u.id === user.id ? "" : `<button class="secondary" data-toggle="${u.id}" data-active="${u.is_active}">${u.is_active ? "Deactivate" : "Activate"}</button>` },
      ])}
      <form id="user-form" class="row" style="margin-top:.8rem">
        <input name="name" placeholder="Name" required><input name="email" type="email" placeholder="Email" required>
        <input name="password" type="password" placeholder="Password (8+)" minlength="8" required>
        <select name="role"><option>buyer</option><option>approver</option><option>finance</option>
          <option>procurement_manager</option><option>admin</option></select>
        <button type="submit">Add user</button></form></div>

    <div class="card"><h3>Approval matrix</h3>
      <p class="muted small">A level is required when the requisition total (incl. GST) is at least its threshold.</p>
      <form id="matrix-form">
        ${table(matrix, [
          { label: "Level", value: m => esc(m.level) },
          { label: "Role", value: m => `<select data-role="${m.level}">${["approver", "procurement_manager", "finance", "admin"]
              .map(r => `<option ${r === m.role ? "selected" : ""}>${r}</option>`).join("")}</select>` },
          { label: "Min amount", value: m => `<input type="number" step="0.01" min="0" value="${esc(m.min_amount)}" data-min="${m.level}">` },
        ])}
        <button type="submit">Save matrix</button></form></div>` : ""}

    <div class="card"><h3>Contract prices</h3>
      <form id="price-form" class="row">
        <select name="product_id">${productOptions}</select>
        <input name="tiers" placeholder="min_qty:price, e.g. 1:500, 10:470" style="flex:1" required>
        <button type="submit">Save prices</button></form></div>

    <div class="card"><h3>Company inventory (used by the Reorder agent)</h3>
      ${table(inventory, [
        { label: "Product", value: i => esc(i.name) }, { label: "On hand", value: i => esc(i.on_hand), num: true },
        { label: "Reorder level", value: i => esc(i.reorder_level), num: true },
        { label: "Reorder qty", value: i => esc(i.reorder_qty), num: true }, { label: "Cost center", value: i => esc(i.cost_center) },
      ])}
      <form id="inv-form" class="row" style="margin-top:.8rem">
        <select name="product_id">${productOptions}</select>
        <input name="on_hand" type="number" min="0" placeholder="On hand" required>
        <input name="reorder_level" type="number" min="0" placeholder="Reorder level" required>
        <input name="reorder_qty" type="number" min="0" placeholder="Reorder qty" required>
        <input name="cost_center" placeholder="Cost center" required>
        <button type="submit">Save</button></form></div>`;

  const on = (id, fn) => { const f = el.querySelector(id); if (f) f.onsubmit = (e) => { e.preventDefault(); action(e.submitter, async () => { await fn(f); render(el, user); }); }; };

  on("#user-form", async (f) => { await post("/api/users", formData(f)); toast("User created"); });
  on("#matrix-form", async (f) => {
    const levels = matrix.map(m => ({ level: m.level, role: f.querySelector(`[data-role="${m.level}"]`).value,
                                      min_amount: f.querySelector(`[data-min="${m.level}"]`).value }));
    await put("/api/approval-matrix", { levels }); toast("Approval matrix saved");
  });
  on("#price-form", async (f) => {
    const tiers = f.tiers.value.split(",").map(t => t.split(":").map(x => x.trim()))
      .map(([q, p]) => ({ min_qty: Number(q), unit_price: p }));
    await put(`/api/catalogue/${f.product_id.value}/prices`, { tiers }); toast("Contract prices saved");
  });
  on("#inv-form", async (f) => {
    const d = formData(f);
    await put(`/api/inventory/${d.product_id}`, { on_hand: +d.on_hand, reorder_level: +d.reorder_level,
                                                  reorder_qty: +d.reorder_qty, cost_center: d.cost_center });
    toast("Inventory saved");
  });

  el.onclick = (e) => {
    const id = e.target.dataset.toggle;
    if (id) action(e.target, async () => {
      await patch(`/api/users/${id}`, { is_active: e.target.dataset.active !== "1" });
      render(el, user);
    });
  };
}
