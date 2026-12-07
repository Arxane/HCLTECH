"""The four specialised agents.

Each agent has:
- observe(conn, company_id): read-only SQL that finds operational issues
- allowed_tools: the only registry tools it may call (guardrail)
- fallback(observations): deterministic rule-based proposals, used when the LLM
  is unavailable or returns no tool calls — so the agents still work offline.
"""
from dataclasses import dataclass
from typing import Callable

from ...config import settings
from ...db import fetch_all


@dataclass
class Agent:
    name: str
    description: str
    allowed_tools: list[str]
    observe: Callable
    fallback: Callable


# ---------- Approval agent ----------
def observe_approvals(conn, company_id):
    return fetch_all(conn,
                     "SELECT r.id AS requisition_id, r.number, r.total, a.level, a.role, "
                     "CAST((julianday('now') - julianday(r.created_at)) * 24 AS INTEGER) AS hours_waiting "
                     "FROM requisitions r JOIN approvals a ON a.requisition_id=r.id AND a.level=r.current_level "
                     "WHERE r.company_id=? AND r.status='PENDING_APPROVAL' AND a.status='PENDING' "
                     "AND (julianday('now') - julianday(r.created_at)) * 24 >= ?",
                     (company_id, settings.AGENT_STALE_APPROVAL_HOURS))


def fallback_approvals(obs):
    return [{"name": "send_reminder", "arguments": {
        "role": o["role"], "entity": "requisition", "entity_id": o["requisition_id"],
        "message": f"Requisition {o['number']} (total {o['total']}) has waited {o['hours_waiting']}h "
                   f"for your level-{o['level']} approval.",
        "reason": "approval pending longer than the allowed time"}} for o in obs]


# ---------- Reorder agent ----------
def observe_reorder(conn, company_id):
    return fetch_all(conn,
                     "SELECT i.product_id, p.name, i.on_hand, i.reorder_level, i.reorder_qty, i.cost_center "
                     "FROM inventory i JOIN products p ON p.id=i.product_id "
                     "WHERE i.company_id=? AND i.on_hand <= i.reorder_level AND i.reorder_qty > 0 "
                     "AND NOT EXISTS (SELECT 1 FROM agent_proposals ap WHERE ap.company_id=i.company_id "
                     "  AND ap.tool='create_reorder_requisition' AND ap.status='PENDING' "
                     "  AND json_extract(ap.args,'$.product_id')=i.product_id) "
                     "AND NOT EXISTS (SELECT 1 FROM requisition_lines rl JOIN requisitions r ON r.id=rl.requisition_id "
                     "  WHERE r.company_id=i.company_id AND rl.product_id=i.product_id AND r.status='PENDING_APPROVAL') "
                     "AND NOT EXISTS (SELECT 1 FROM po_lines pl JOIN purchase_orders po ON po.id=pl.po_id "
                     "  WHERE po.company_id=i.company_id AND pl.product_id=i.product_id AND po.status<>'RECEIVED')",
                     (company_id,))


def fallback_reorder(obs):
    return [{"name": "create_reorder_requisition", "arguments": {
        "product_id": o["product_id"], "quantity": o["reorder_qty"], "cost_center": o["cost_center"],
        "reason": f"{o['name']}: on hand {o['on_hand']} <= reorder level {o['reorder_level']}"}} for o in obs]


# ---------- Invoice agent ----------
def observe_invoices(conn, company_id):
    return fetch_all(conn,
                     "SELECT i.id AS invoice_id, i.supplier_invoice_no, i.total, po.number AS po_number, "
                     "json_extract(i.match_result,'$.checked_at') AS checked_at, "
                     "EXISTS (SELECT 1 FROM grns g WHERE g.po_id=i.po_id "
                     "  AND g.received_at > json_extract(i.match_result,'$.checked_at')) AS new_grn "
                     "FROM invoices i JOIN purchase_orders po ON po.id=i.po_id "
                     "WHERE i.company_id=? AND i.status='ON_HOLD'", (company_id,))


def fallback_invoices(obs):
    calls = []
    for o in obs:
        if o["new_grn"]:
            calls.append({"name": "rematch_invoice", "arguments": {
                "invoice_id": o["invoice_id"], "reason": "new goods receipt recorded after the last match"}})
        else:
            calls.append({"name": "send_reminder", "arguments": {
                "role": "finance", "entity": "invoice", "entity_id": o["invoice_id"],
                "message": f"Invoice {o['supplier_invoice_no']} for {o['po_number']} is on hold: "
                           f"resolve the discrepancy with the supplier.",
                "reason": "invoice on hold with no new goods receipt"}})
    return calls


# ---------- Delivery agent ----------
def observe_deliveries(conn, company_id):
    return fetch_all(conn,
                     "SELECT po.id AS po_id, po.number, po.expected_date, sp.name AS supplier, "
                     "(SELECT SUM(pl.quantity) FROM po_lines pl WHERE pl.po_id=po.id) - "
                     "COALESCE((SELECT SUM(gl.received_qty - gl.damaged_qty) FROM grn_lines gl "
                     "  JOIN po_lines pl ON pl.id=gl.po_line_id WHERE pl.po_id=po.id),0) AS backorder_qty "
                     "FROM purchase_orders po JOIN suppliers sp ON sp.id=po.supplier_id "
                     "WHERE po.company_id=? AND po.status<>'RECEIVED' AND po.expected_date < date('now')",
                     (company_id,))


def fallback_deliveries(obs):
    return [{"name": "send_reminder", "arguments": {
        "role": "buyer", "entity": "purchase_order", "entity_id": o["po_id"],
        "message": f"{o['number']} from {o['supplier']} was due {o['expected_date']}; "
                   f"{o['backorder_qty']} unit(s) still on backorder. Follow up with the supplier.",
        "reason": "delivery overdue"}} for o in obs]


AGENTS = {
    "approval": Agent("approval", "Finds requisitions stuck in approval and reminds the responsible role.",
                      ["send_reminder"], observe_approvals, fallback_approvals),
    "reorder": Agent("reorder", "Finds products at or below their reorder level and proposes replenishment.",
                     ["create_reorder_requisition"], observe_reorder, fallback_reorder),
    "invoice": Agent("invoice", "Reviews invoices on hold, re-runs matching when new receipts exist, "
                                "otherwise alerts finance.", ["rematch_invoice", "send_reminder"],
                     observe_invoices, fallback_invoices),
    "delivery": Agent("delivery", "Finds overdue purchase orders with backorders and alerts buyers.",
                      ["send_reminder"], observe_deliveries, fallback_deliveries),
}
