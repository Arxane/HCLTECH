// Approval inbox: requisitions waiting at a level assigned to the user's role.
import { get, post } from "../api.js";
import { action, esc, money, table, toast } from "../ui.js";
import { detail } from "./requisitions.js";

export async function render(el) {
  const pending = await get("/api/approvals/pending");
  el.innerHTML = `
    <h2>Pending approvals</h2>
    <div class="card">${table(pending, [
      { label: "Requisition", value: r => `<a href="#" data-view="${r.id}">${esc(r.number)}</a>` },
      { label: "Buyer", value: r => esc(r.buyer_name) },
      { label: "Cost center", value: r => esc(r.cost_center) },
      { label: "Total", value: r => money(r.total), num: true },
      { label: "Level", value: r => esc(r.step_level) },
      { label: "Comment", value: r => `<input data-comment="${r.id}" placeholder="optional">` },
      { label: "", value: r => `<button class="ok" data-decide="APPROVE" data-id="${r.id}">Approve</button>
                                <button class="bad" data-decide="REJECT" data-id="${r.id}">Reject</button>` },
    ], "Nothing is waiting for your approval.")}</div>
    <div id="detail"></div>`;

  el.onclick = async (e) => {
    const { view, decide, id } = e.target.dataset;
    if (view) {
      e.preventDefault();
      el.querySelector("#detail").innerHTML = detail(await get(`/api/requisitions/${view}`));
    }
    if (decide) {
      const comment = el.querySelector(`[data-comment="${id}"]`).value;
      action(e.target, async () => {
        const res = await post(`/api/approvals/${id}/decision`, { decision: decide, comment });
        toast(`Result: ${res.status}${res.reason ? " — " + res.reason : ""}`);
        render(el);
      });
    }
  };
}
