"""Decision context for approvers: the live state of everything that bears on
approving one requisition — budget impact, competing requests, prices, stock,
delivery, what is already on order, recent purchases, possible duplicates and
the requester's history — plus warnings computed from those facts.

Read-only: nothing here changes data. All money is Decimal.
"""
from datetime import date, timedelta

from ..db import fetch_all, fetch_one
from ..money import D, q, s
from . import budget, pricing, requisitions

HIGH_UTILISATION_PCT = D(90)          # warn when approval would push a budget past this


def _warn(warnings: list, severity: str, message: str) -> None:
    warnings.append({"severity": severity, "message": message})


def _budget_impact(conn, req: dict, warnings: list) -> dict | None:
    b = budget.get(conn, req["company_id"], req["cost_center"])
    if not b:
        _warn(warnings, "critical", f"Cost center {req['cost_center']} has no budget for {budget.fiscal_year()}.")
        return None
    total, amount, committed = D(req["total"]), D(b["amount"]), D(b["committed"])
    available = amount - committed
    other_pending = sum((D(r["total"]) for r in fetch_all(
        conn, "SELECT total FROM requisitions WHERE company_id=? AND cost_center=? AND status='PENDING_APPROVAL' "
              "AND id<>?", (req["company_id"], req["cost_center"], req["id"]))), D(0))
    pending_count = conn.execute(
        "SELECT COUNT(*) FROM requisitions WHERE company_id=? AND cost_center=? AND status='PENDING_APPROVAL' AND id<>?",
        (req["company_id"], req["cost_center"], req["id"])).fetchone()[0]
    after = available - total
    util_now = q(committed / amount * 100) if amount else D(0)
    util_after = q((committed + total) / amount * 100) if amount else D(0)

    if after < 0:
        _warn(warnings, "critical", f"Not enough budget: approving needs {s(total)} but only {s(available)} is "
                                    f"available in {req['cost_center']}. Final approval will be blocked.")
    elif util_after > HIGH_UTILISATION_PCT:
        _warn(warnings, "warning", f"{req['cost_center']} budget would be {util_after}% used after this approval.")
    if after >= 0 and after - other_pending < 0:
        _warn(warnings, "warning", f"{pending_count} other pending requisition(s) on {req['cost_center']} total "
                                   f"{s(other_pending)}; not all of them can be approved after this one.")
    return {"cost_center": req["cost_center"], "fiscal_year": b["fiscal_year"], "amount": s(amount),
            "committed": s(committed), "available": s(available), "this_requisition": s(total),
            "available_after": s(after), "utilisation_now_pct": s(util_now), "utilisation_after_pct": s(util_after),
            "other_pending_count": pending_count, "other_pending_total": s(other_pending),
            "available_after_all_pending": s(after - other_pending)}


def _line_context(conn, req: dict, line: dict, warnings: list) -> dict:
    cid, pid, qty = req["company_id"], line["product_id"], line["quantity"]
    p = fetch_one(conn, "SELECT p.*, sp.name AS supplier_name FROM products p JOIN suppliers sp ON sp.id=p.supplier_id "
                        "WHERE p.id=?", (pid,))
    current = pricing.unit_price(conn, cid, pid, qty)
    expected = date.today() + timedelta(days=p["lead_time_days"])
    inv = fetch_one(conn, "SELECT on_hand, reorder_level FROM inventory WHERE company_id=? AND product_id=?", (cid, pid))
    on_order = conn.execute(
        "SELECT COALESCE(SUM(pl.quantity),0) - COALESCE((SELECT SUM(gl.received_qty - gl.damaged_qty) FROM grn_lines gl "
        "  JOIN po_lines pl2 ON pl2.id=gl.po_line_id JOIN purchase_orders po2 ON po2.id=pl2.po_id "
        "  WHERE po2.company_id=? AND pl2.product_id=? AND po2.status<>'RECEIVED'),0) "
        "FROM po_lines pl JOIN purchase_orders po ON po.id=pl.po_id "
        "WHERE po.company_id=? AND pl.product_id=? AND po.status<>'RECEIVED'", (cid, pid, cid, pid)).fetchone()[0]
    recent = fetch_one(conn, "SELECT COALESCE(SUM(pl.quantity),0) AS qty, COUNT(DISTINCT po.id) AS orders "
                             "FROM po_lines pl JOIN purchase_orders po ON po.id=pl.po_id "
                             "WHERE po.company_id=? AND pl.product_id=? AND po.created_at >= datetime('now','-90 days')",
                       (cid, pid))
    duplicates = [r["number"] for r in fetch_all(
        conn, "SELECT DISTINCT r.number FROM requisitions r JOIN requisition_lines rl ON rl.requisition_id=r.id "
              "WHERE r.company_id=? AND rl.product_id=? AND r.id<>? AND r.status IN ('PENDING_APPROVAL','APPROVED') "
              "AND r.created_at >= datetime('now','-30 days')", (cid, pid, req["id"]))]

    name = p["name"]
    if current is None:
        _warn(warnings, "critical", f"{name} is no longer in the contract catalogue.")
    elif current != D(line["unit_price"]):
        _warn(warnings, "warning", f"{name}: contract price is now {s(current)} (requested at {line['unit_price']}).")
    if p["stock_qty"] < qty:
        _warn(warnings, "warning", f"{name}: supplier has only {p['stock_qty']} in stock for {qty} requested.")
    if expected.isoformat() > req["required_date"]:
        _warn(warnings, "warning", f"{name}: earliest delivery {expected.isoformat()} is after the required date "
                                   f"{req['required_date']}.")
    if duplicates:
        _warn(warnings, "warning", f"{name} is also on recent requisition(s) {', '.join(duplicates)}: possible duplicate.")
    if inv and inv["on_hand"] > inv["reorder_level"]:
        _warn(warnings, "info", f"{name}: {inv['on_hand']} already in company stock (reorder level {inv['reorder_level']}).")
    if on_order > 0:
        _warn(warnings, "info", f"{name}: {on_order} unit(s) already on order and not yet received.")

    return {"product_id": pid, "name": name, "sku": p["sku"], "supplier_name": p["supplier_name"], "quantity": qty,
            "requested_unit_price": line["unit_price"], "current_unit_price": s(current) if current is not None else None,
            "line_total": s(D(line["line_subtotal"]) + D(line["line_gst"])), "supplier_stock": p["stock_qty"],
            "lead_time_days": p["lead_time_days"], "expected_delivery": expected.isoformat(),
            "company_on_hand": inv["on_hand"] if inv else None, "reorder_level": inv["reorder_level"] if inv else None,
            "on_order": on_order, "bought_last_90_days": recent["qty"], "orders_last_90_days": recent["orders"],
            "possible_duplicates": duplicates}


def _requester(conn, req: dict) -> dict:
    rows = fetch_all(conn, "SELECT status, COUNT(*) AS n FROM requisitions WHERE company_id=? AND buyer_id=? "
                           "AND id<>? AND created_at >= datetime('now','-90 days') GROUP BY status",
                     (req["company_id"], req["buyer_id"], req["id"]))
    approved_value = sum((D(r["total"]) for r in fetch_all(
        conn, "SELECT total FROM requisitions WHERE company_id=? AND buyer_id=? AND status='APPROVED' "
              "AND created_at >= datetime('now','-90 days')", (req["company_id"], req["buyer_id"]))), D(0))
    return {"name": req["buyer_name"], "last_90_days": {r["status"]: r["n"] for r in rows},
            "approved_value_90_days": s(approved_value)}


def build(conn, user, req_id: int) -> dict:
    req = requisitions.detail(conn, user.company_id, req_id)
    warnings: list = []
    step = next((a for a in req["approvals"] if a["level"] == req["current_level"]), None)
    if req["status"] != "PENDING_APPROVAL":
        can_decide, reason = False, f"Requisition is {req['status']}."
    elif step["role"] != user.role:
        can_decide, reason = False, f"The current step (level {step['level']}) belongs to {step['role']}."
    elif req["buyer_id"] == user.id:
        can_decide, reason = False, "You cannot approve your own requisition."
    else:
        can_decide, reason = True, ""

    budget_info = _budget_impact(conn, req, warnings)
    lines = [_line_context(conn, req, l, warnings) for l in req["lines"]]
    order = {"critical": 0, "warning": 1, "info": 2}
    warnings.sort(key=lambda w: order[w["severity"]])
    return {"requisition": req, "current_step": step, "can_decide": can_decide, "cannot_decide_reason": reason,
            "budget": budget_info, "all_budgets": budget.list_all(conn, user.company_id), "lines": lines,
            "requester": _requester(conn, req), "warnings": warnings}
