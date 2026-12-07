// Home: notifications for the user's role (written by AI-C agents).
import { get } from "../api.js";
import { esc, table } from "../ui.js";

export async function render(el, user) {
  const notes = await get("/api/notifications");
  el.innerHTML = `
    <h2>Welcome, ${esc(user.name)}</h2>
    <div class="card">
      <h3>Notifications for ${esc(user.role.replace("_", " "))}</h3>
      ${table(notes, [
        { label: "When (UTC)", value: n => esc(n.created_at) },
        { label: "Message", value: n => esc(n.message) },
        { label: "Source", value: n => esc(n.source) },
      ], "No notifications.")}
    </div>`;
}
