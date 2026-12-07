// Budget dashboard (Chart.js) and budget editing for admin/finance.
import { get, put } from "../api.js";
import { action, esc, formData, money, table, toast } from "../ui.js";

let chart;

export async function render(el, user) {
  const data = await get("/api/budgets");
  const canEdit = ["admin", "finance"].includes(user.role);
  el.innerHTML = `
    <h2>Budgets ${esc(data.fiscal_year)}</h2>
    <div class="card"><canvas id="budget-chart" height="90"></canvas></div>
    <div class="card">${table(data.budgets, [
      { label: "Cost center", value: b => esc(b.cost_center) },
      { label: "Budget", value: b => money(b.amount), num: true },
      { label: "Committed (POs)", value: b => money(b.committed), num: true },
      { label: "Available", value: b => money(b.available), num: true },
    ])}</div>
    ${canEdit ? `<form class="card row" id="budget-form">
      <input name="cost_center" placeholder="Cost center" required>
      <input name="amount" type="number" step="0.01" min="0" placeholder="Annual amount" required>
      <button type="submit">Set budget</button></form>` : ""}`;

  if (window.Chart) {
    chart?.destroy();
    chart = new Chart(el.querySelector("#budget-chart"), {
      type: "bar",
      data: {
        labels: data.budgets.map(b => b.cost_center),
        datasets: [
          { label: "Committed", data: data.budgets.map(b => Number(b.committed)), backgroundColor: "#2f5aa8" },
          { label: "Available", data: data.budgets.map(b => Number(b.available)), backgroundColor: "#b9cbe9" },
        ],
      },
      options: { indexAxis: "y", scales: { x: { stacked: true }, y: { stacked: true } } },
    });
  }

  const form = el.querySelector("#budget-form");
  if (form) form.onsubmit = (e) => {
    e.preventDefault();
    action(e.submitter, async () => { await put("/api/budgets", formData(form)); toast("Budget saved"); render(el, user); });
  };
}
