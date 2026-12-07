// App entry: login/registration, role-based navigation and hash routing.
import { post, session } from "./api.js";
import { action, esc, formData, toast } from "./ui.js";

import * as home from "./views/home.js";
import * as catalogue from "./views/catalogue.js";
import * as cart from "./views/cart.js";
import * as assistant from "./views/assistant.js";
import * as requisitions from "./views/requisitions.js";
import * as approvals from "./views/approvals.js";
import * as orders from "./views/orders.js";
import * as invoices from "./views/invoices.js";
import * as budgets from "./views/budgets.js";
import * as knowledge from "./views/knowledge.js";
import * as agents from "./views/agents.js";
import * as admin from "./views/admin.js";
import * as audit from "./views/audit.js";

const ALL = ["buyer", "approver", "finance", "procurement_manager", "admin"];

// route -> [label, group, module, roles allowed to see it]
const ROUTES = {
  home: ["Home", "General", home, ALL],
  catalogue: ["Catalogue", "Buying", catalogue, ALL],
  cart: ["Cart", "Buying", cart, ["buyer", "procurement_manager"]],
  assistant: ["Buying Assistant (AI)", "Buying", assistant, ["buyer", "procurement_manager"]],
  requisitions: ["Requisitions", "Buying", requisitions, ALL],
  approvals: ["Approvals", "Workflow", approvals, ["approver", "finance", "procurement_manager", "admin"]],
  orders: ["Purchase Orders & GRN", "Workflow", orders, ALL],
  invoices: ["Invoices & Payments", "Finance", invoices, ["finance", "procurement_manager", "admin"]],
  budgets: ["Budgets", "Finance", budgets, ALL],
  knowledge: ["Knowledge Assistant (AI)", "AI", knowledge, ALL],
  agents: ["Operations Agents (AI)", "AI", agents, ["procurement_manager", "admin"]],
  admin: ["Administration", "Admin", admin, ["admin", "procurement_manager"]],
  audit: ["Audit Log", "Admin", audit, ["admin", "finance", "procurement_manager"]],
};

const $ = (id) => document.getElementById(id);

function showAuth() {
  $("auth-screen").classList.remove("hidden");
  $("app-screen").classList.add("hidden");
}

function showApp() {
  const user = session.user;
  $("auth-screen").classList.add("hidden");
  $("app-screen").classList.remove("hidden");
  $("who").textContent = `${user.name} · ${user.role.replace("_", " ")} · ${user.company_name}`;
  let group = "";
  $("nav").innerHTML = Object.entries(ROUTES)
    .filter(([, r]) => r[3].includes(user.role))
    .map(([key, [label, g]]) => {
      const header = g !== group ? `<div class="group">${esc(g)}</div>` : "";
      group = g;
      return `${header}<a href="#${key}" data-route="${key}">${esc(label)}</a>`;
    }).join("");
  route();
}

async function route() {
  if (!session.user) return showAuth();
  const key = location.hash.slice(1) || "home";
  const r = ROUTES[key];
  if (!r || !r[3].includes(session.user.role)) { location.hash = "home"; return; }
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("active", a.dataset.route === key));
  const view = $("view");
  view.innerHTML = `<p class="muted">Loading…</p>`;
  try { await r[2].render(view, session.user); }
  catch (e) { view.innerHTML = `<div class="card bad">${esc(e.message)}</div>`; }
}

// ---------- auth events ----------
$("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  action(e.submitter, async () => {
    const res = await post("/api/auth/login", formData(e.target));
    session.save(res.token, res.user);
    showApp();
  });
});

$("register-form").addEventListener("submit", (e) => {
  e.preventDefault();
  action(e.submitter, async () => {
    await post("/api/auth/register-company", formData(e.target));
    toast("Company registered. Sign in with the admin account.");
    $("register-form").classList.add("hidden");
    $("login-form").classList.remove("hidden");
  });
});

$("show-register").onclick = (e) => { e.preventDefault(); $("login-form").classList.add("hidden"); $("register-form").classList.remove("hidden"); };
$("show-login").onclick = (e) => { e.preventDefault(); $("register-form").classList.add("hidden"); $("login-form").classList.remove("hidden"); };
$("logout").onclick = async () => { try { await post("/api/auth/logout"); } catch { } session.clear(); showAuth(); };

window.addEventListener("hashchange", route);
session.user ? showApp() : showAuth();
