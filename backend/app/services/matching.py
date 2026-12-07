"""Supplier invoices, three-way matching (PO vs GRN vs invoice) and sandbox payment."""
import json
import secrets
from datetime import datetime, timezone

from .. import audit
from ..db import fetch_all, fetch_one
from ..errors import BusinessError, NotFound
from ..money import D, q, s
from . import orders


def _invoiced_elsewhere(conn, po_line_id: int, invoice_id: int) -> int:
    """Quantity already billed on other invoices that were accepted (MATCHED or PAID).
    Invoices on hold do not count, so a corrected invoice can replace a rejected one."""
    return conn.execute("SELECT COALESCE(SUM(il.quantity),0) FROM invoice_lines il "
                        "JOIN invoices i ON i.id=il.invoice_id "
                        "WHERE il.po_line_id=? AND il.invoice_id<>? AND i.status IN ('MATCHED','PAID')",
                        (po_line_id, invoice_id)).fetchone()[0]


def three_way_match(conn, invoice_id: int) -> dict:
    """Compare each invoice line with its PO line (price) and GRN (accepted qty).
    Discrepancies beyond the company tolerance put the invoice ON_HOLD."""
    inv = fetch_one(conn, "SELECT i.*, c.match_tolerance_pct FROM invoices i JOIN companies c ON c.id=i.company_id "
                          "WHERE i.id=?", (invoice_id,))
    tol = D(inv["match_tolerance_pct"])
    po_lines = {l["id"]: l for l in orders.po_lines_with_receipts(conn, inv["po_id"])}
    results, ok = [], True
    for il in fetch_all(conn, "SELECT * FROM invoice_lines WHERE invoice_id=?", (invoice_id,)):
        pl = po_lines[il["po_line_id"]]
        billable = pl["accepted"] - _invoiced_elsewhere(conn, pl["id"], invoice_id)
        po_price, inv_price = D(pl["unit_price"]), D(il["unit_price"])
        diff_pct = q(abs(inv_price - po_price) / po_price * 100) if po_price else D(0)
        issues = []
        if il["quantity"] > billable:
            issues.append(f"invoiced qty {il['quantity']} > received & accepted qty not yet invoiced ({billable})")
        if diff_pct > tol:
            issues.append(f"price {s(inv_price)} differs from PO price {s(po_price)} by {diff_pct}% (> {tol}%)")
        ok = ok and not issues
        results.append({"po_line_id": pl["id"], "product": pl["name"], "ordered": pl["quantity"],
                        "accepted": pl["accepted"], "invoiced_qty": il["quantity"], "po_price": s(po_price),
                        "invoice_price": s(inv_price), "price_diff_pct": s(diff_pct), "issues": issues})
    result = {"matched": ok, "tolerance_pct": s(tol), "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
              "lines": results}
    if inv["status"] != "PAID":
        conn.execute("UPDATE invoices SET status=?, match_result=? WHERE id=?",
                     ("MATCHED" if ok else "ON_HOLD", json.dumps(result), invoice_id))
    return result


def create_invoice(conn, user, data: dict) -> int:
    """Must run inside db.transaction()."""
    po = orders.get_po(conn, user.company_id, data["po_id"])
    po_lines = {l["id"]: l for l in po["lines"]}
    subtotal, gst = D(0), D(0)
    for il in data["lines"]:
        pl = po_lines.get(il["po_line_id"])
        if not pl:
            raise BusinessError(f"PO line {il['po_line_id']} does not belong to PO {po['number']}")
        line_sub = q(D(il["unit_price"]) * il["quantity"])
        subtotal += line_sub
        gst += q(line_sub * D(pl["gst_rate"]) / 100)
    if fetch_one(conn, "SELECT id FROM invoices WHERE company_id=? AND po_id=? AND supplier_invoice_no=?",
                 (user.company_id, po["id"], data["supplier_invoice_no"])):
        raise BusinessError("This supplier invoice number is already recorded for this PO")

    cur = conn.execute("INSERT INTO invoices (company_id, po_id, supplier_invoice_no, invoice_date, subtotal, "
                       "gst_total, total, status, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                       (user.company_id, po["id"], data["supplier_invoice_no"], str(data["invoice_date"]),
                        s(subtotal), s(gst), s(subtotal + gst), "ON_HOLD", user.id))
    for il in data["lines"]:
        conn.execute("INSERT INTO invoice_lines (invoice_id, po_line_id, quantity, unit_price) VALUES (?,?,?,?)",
                     (cur.lastrowid, il["po_line_id"], il["quantity"], s(il["unit_price"])))
    result = three_way_match(conn, cur.lastrowid)
    audit.log_user(conn, user, "INVOICE_RECORDED", "invoice", cur.lastrowid, {"matched": result["matched"]})
    return cur.lastrowid


def get_invoice(conn, company_id: int, invoice_id: int) -> dict:
    inv = fetch_one(conn, "SELECT i.*, po.number AS po_number FROM invoices i JOIN purchase_orders po ON po.id=i.po_id "
                          "WHERE i.id=? AND i.company_id=?", (invoice_id, company_id))
    if not inv:
        raise NotFound("Invoice not found")
    inv["match_result"] = json.loads(inv["match_result"])
    inv["payment"] = fetch_one(conn, "SELECT * FROM payments WHERE invoice_id=?", (invoice_id,))
    return inv


def list_invoices(conn, company_id: int) -> list[dict]:
    rows = fetch_all(conn, "SELECT i.*, po.number AS po_number FROM invoices i JOIN purchase_orders po ON po.id=i.po_id "
                           "WHERE i.company_id=? ORDER BY i.id DESC", (company_id,))
    for r in rows:
        r["match_result"] = json.loads(r["match_result"])
    return rows


def pay(conn, user, invoice_id: int) -> dict:
    """Sandbox payment: no real money moves; a SANDBOX reference is generated.
    Must run inside db.transaction(); payments.invoice_id is UNIQUE so an invoice is paid once."""
    inv = get_invoice(conn, user.company_id, invoice_id)
    if inv["status"] == "PAID":
        raise BusinessError("Invoice is already paid")
    if inv["status"] != "MATCHED":
        raise BusinessError("Only three-way matched invoices can be paid")
    ref = f"SANDBOX-{secrets.token_hex(6).upper()}"
    conn.execute("INSERT INTO payments (company_id, invoice_id, amount, reference, status, paid_by) VALUES (?,?,?,?,?,?)",
                 (user.company_id, invoice_id, inv["total"], ref, "SUCCESS", user.id))
    conn.execute("UPDATE invoices SET status='PAID' WHERE id=?", (invoice_id,))
    audit.log_user(conn, user, "PAYMENT_RELEASED", "invoice", invoice_id, {"amount": inv["total"], "reference": ref})
    return {"invoice_id": invoice_id, "amount": inv["total"], "reference": ref, "status": "SUCCESS"}
