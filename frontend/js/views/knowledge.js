// AI-B: RAG Knowledge Assistant (ask) + document management (upload, approve).
import { api, get, post } from "../api.js";
import { action, badge, esc, table, toast } from "../ui.js";

export async function render(el, user) {
  const isManager = ["procurement_manager", "admin"].includes(user.role);
  const docs = await get("/api/ai/rag/documents");
  el.innerHTML = `
    <h2>Knowledge Assistant <span class="badge">AI-B</span></h2>
    <form class="card ai-box" id="ask">
      <label>Ask about procurement policies and approved documents
        <input name="question" required placeholder="e.g. Who must approve a requisition of INR 75,000?"></label>
      <button class="ai" type="submit">Ask</button>
      <div id="answer"></div>
    </form>
    <div class="card">
      <h3>Documents</h3>
      ${table(docs, [
        { label: "Title", value: d => esc(d.title) },
        { label: "Version", value: d => "v" + esc(d.version) },
        { label: "Status", value: d => badge(d.status) },
        { label: "Chunks", value: d => esc(d.chunks), num: true },
        { label: "", value: d => isManager && d.status === "DRAFT" ? `<button data-approve="${d.id}">Approve & index</button>` : "" },
      ], "No documents yet.")}
      ${isManager ? `<form id="upload" class="row" style="margin-top:.8rem">
        <input name="title" placeholder="Title (same title = new version)" required>
        <input name="file" type="file" accept=".pdf,.md,.markdown" required>
        <button type="submit">Upload</button></form>` : ""}
    </div>`;

  const ask = el.querySelector("#ask");
  ask.onsubmit = (e) => {
    e.preventDefault();
    action(e.submitter, async () => {
      const a = await post("/api/ai/rag/ask", { question: ask.question.value });
      el.querySelector("#answer").innerHTML = `
        <div class="msg bot" style="margin-top:.8rem"><pre>${esc(a.answer)}</pre></div>
        <p>Confidence: ${badge(a.confidence)}
          ${a.needs_follow_up ? ` · <span class="warn">Follow-up recommended${a.follow_up_reason ? ": " + esc(a.follow_up_reason) : ""}</span>` : ""}</p>
        ${a.sources.length ? "<h3>Sources</h3>" + table(a.sources, [
          { label: "Ref", value: s => esc(s.id) },
          { label: "Document", value: s => `${esc(s.title)} v${esc(s.version)}` },
          { label: "Similarity", value: s => esc(s.score), num: true },
          { label: "Excerpt", value: s => `<span class="small">${esc(s.excerpt)}…</span>` },
        ]) : ""}`;
    });
  };

  el.querySelector("table")?.addEventListener("click", (e) => {
    const id = e.target.dataset.approve;
    if (id) action(e.target, async () => {
      const r = await post(`/api/ai/rag/documents/${id}/approve`);
      toast(`Approved and indexed (${r.chunks} chunks).`);
      render(el, user);
    });
  });

  const up = el.querySelector("#upload");
  if (up) up.onsubmit = (e) => {
    e.preventDefault();
    action(e.submitter, async () => {
      await api("POST", "/api/ai/rag/documents", undefined, { form: new FormData(up) });
      toast("Uploaded as DRAFT. Approve it to make it searchable.");
      render(el, user);
    });
  };
}
