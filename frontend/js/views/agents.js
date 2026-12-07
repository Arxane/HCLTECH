// AI-C: run operations agents, review the human approval queue.
import { get, post } from "../api.js";
import { action, badge, esc, table, toast } from "../ui.js";

export async function render(el) {
  const proposals = await get("/api/ai/agents/proposals");
  el.innerHTML = `
    <h2>Operations Agents <span class="badge">AI-C</span></h2>
    <form class="card ai-box row" id="run">
      <input name="goal" placeholder="Optional goal, e.g. 'check overdue deliveries' (empty = all agents)" style="flex:1">
      <button class="ai" type="submit">Run agents</button>
    </form>
    <div id="report"></div>
    <div class="card">
      <h3>Agent actions & human approval queue</h3>
      ${table(proposals, [
        { label: "#", value: p => esc(p.id) },
        { label: "Agent", value: p => esc(p.agent) },
        { label: "Tool", value: p => esc(p.tool) + (p.sensitive ? ` <span class="badge">needs human</span>` : "") },
        { label: "Arguments", value: p => `<pre>${esc(JSON.stringify(p.args, null, 1))}</pre>` },
        { label: "Status", value: p => badge(p.status) },
        { label: "Result", value: p => `<pre>${esc(p.result || "")}</pre>` },
        { label: "", value: p => p.status === "PENDING" ? `<button class="ok" data-d="APPROVE" data-id="${p.id}">Approve</button>
                                                          <button class="bad" data-d="REJECT" data-id="${p.id}">Reject</button>` : esc(p.decided_by_name || "") },
      ], "No agent activity yet.")}
    </div>`;

  const form = el.querySelector("#run");
  form.onsubmit = (e) => {
    e.preventDefault();
    action(e.submitter, async () => {
      const r = await post("/api/ai/agents/run", { goal: form.goal.value || null });
      await render(el);
      el.querySelector("#report").innerHTML = `<div class="card"><h3>Run report</h3>${table(r.agents, [
        { label: "Agent", value: a => esc(a.agent) },
        { label: "Issues found", value: a => esc(a.observations), num: true },
        { label: "Planner", value: a => esc(a.planner || "—") },
        { label: "Actions", value: a => a.actions.map(x => `${esc(x.tool)}: ${badge(x.status)}`).join("<br>") || "—" },
      ])}</div>`;
    });
  };

  el.onclick = (e) => {
    const { d, id } = e.target.dataset;
    if (d) action(e.target, async () => {
      const r = await post(`/api/ai/agents/proposals/${id}/decision`, { decision: d });
      toast(`Proposal ${r.status}${r.error ? ": " + r.error : ""}`);
      render(el);
    });
  };
}
