// AI-A: Smart Buying Assistant chat. Clarifying questions loop until requirements are complete.
import { get, post } from "../api.js";
import { action, esc, money, table, toast } from "../ui.js";

export async function render(el) {
  const budgets = await get("/api/budgets");
  const history = [];          // buyer messages so far; sent together so the LLM sees the full requirement
  el.innerHTML = `
    <h2>Smart Buying Assistant <span class="badge">AI-A</span></h2>
    <div class="card ai-box">
      <div class="chat" id="chat"><div class="msg bot">Describe what you need, e.g.
        "10 laptops with 16GB RAM for new developers by the end of the month".</div></div>
      <form id="ask" class="row">
        <select name="cost_center"><option value="">Cost center (optional)</option>
          ${budgets.budgets.map(b => `<option>${esc(b.cost_center)}</option>`).join("")}</select>
        <input name="message" placeholder="Your requirement…" style="flex:1" required>
        <button class="ai" type="submit">Send</button>
        <button class="secondary" type="button" id="reset">New request</button>
      </form>
    </div>
    <div id="result"></div>`;

  const chat = el.querySelector("#chat");
  const say = (who, text) => { chat.insertAdjacentHTML("beforeend", `<div class="msg ${who}">${esc(text)}</div>`); chat.scrollTop = 1e9; };
  const form = el.querySelector("#ask");

  el.querySelector("#reset").onclick = () => render(el);
  form.onsubmit = (e) => {
    e.preventDefault();
    const text = form.message.value.trim();
    if (!text) return;
    history.push(text);
    say("user", text);
    form.message.value = "";
    action(e.submitter, async () => {
      const res = await post("/api/ai/buying/recommend", { message: history.join("\n"), cost_center: form.cost_center.value || null });
      if (res.status === "NEEDS_CLARIFICATION") { say("bot", res.question); return; }
      say("bot", res.explanation + (res.ai_explained ? "" : " (template explanation — AI unavailable)"));
      showResult(el.querySelector("#result"), res);
    });
  };
}

function showResult(box, res) {
  box.innerHTML = res.items.map(it => `
    <div class="card">
      <h3>${esc(it.requirement.quantity)} × ${esc(it.requirement.product_type)}
        <span class="muted small">${esc(it.requirement.specifications.join(", "))}</span></h3>
      ${table(it.options, [
        { label: "Product", value: o => `<strong>${esc(o.name)}</strong><br><span class="muted small">${esc(o.supplier_name)}</span>` },
        { label: "Unit price", value: o => money(o.unit_price), num: true },
        { label: "Total incl. GST", value: o => money(o.line_total), num: true },
        { label: "Delivery", value: o => esc(o.expected_delivery) },
        { label: "Checks", value: o => o.warnings.length ? `<span class="warn">${o.warnings.map(esc).join("<br>")}</span>` : `<span class="ok">OK</span>` },
        { label: "", value: o => `<button data-add="${o.product_id}" data-qty="${o.quantity}">Add to cart</button>` },
      ], "No matching product in your contract catalogue.")}
    </div>`).join("") +
    `<div class="card"><strong>Estimated total (best options): ${money(res.estimated_total)}</strong>
      ${res.budget ? ` · ${esc(res.budget.cost_center)} available ${money(res.budget.available)} —
        ${res.budget.within_budget ? `<span class="ok">within budget</span>` : `<span class="bad">exceeds budget</span>`}` : ""}
      <p class="muted small">All prices, GST, stock and budget figures are calculated by the backend, not by the AI.</p></div>`;

  box.onclick = (e) => {
    const { add, qty } = e.target.dataset;
    if (add) action(e.target, async () => {
      const cart = await post("/api/cart/items", { product_id: Number(add), quantity: Number(qty) });
      toast(`Added to cart. Cart total ${money(cart.total)}`);
    });
  };
}
