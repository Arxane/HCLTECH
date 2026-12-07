// Audit trail: every human and agent action.
import { get } from "../api.js";
import { esc, table } from "../ui.js";

export async function render(el) {
  const rows = await get("/api/audit");
  el.innerHTML = `
    <h2>Audit log</h2>
    <div class="card">${table(rows, [
      { label: "When (UTC)", value: r => esc(r.created_at) },
      { label: "Actor", value: r => `<span class="badge">${esc(r.actor_type)}</span> ${esc(r.actor)}` },
      { label: "Action", value: r => esc(r.action) },
      { label: "Entity", value: r => esc(r.entity ? `${r.entity} ${r.entity_id ?? ""}` : "") },
      { label: "Details", value: r => `<pre>${esc(r.details)}</pre>` },
    ])}</div>`;
}
