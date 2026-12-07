"""Purchase orders (one per supplier per requisition), goods receipts and backorders."""
from datetime import date, timedelta

from .. import audit
from ..db import fetch_all, fetch_one, next_number
from ..errors import BusinessError, NotFound
from ..money import D, s
from . import budget


def generate_pos(conn, req: dict) -> list[int]:
    """Commit the budget and create POs. Must run inside db.transaction() so the
    budget commit and the PO rows succeed or fail together."""
    budget.commit(conn, req["company_id"], req["cost_center"], req["total"])
    lines = fetch_all(conn, "SELECT rl.*, p.supplier_id, p.lead_time_days FROM requisition_lines rl "
                            "JOIN products p ON p.id=rl.product_id WHERE rl.requisition_id=?", (req["id"],))
    by_supplier: dict[int, list[dict]] = {}
    for l in lines:
        by_supplier.setdefault(l["supplier_id"], []).append(l)

    po_ids = []
    for supplier_id, sl in by_supplier.items():
        total = sum((D(l["line_subtotal"]) + D(l["line_gst"]) for l in sl), D(0))
        expected = date.today() + timedelta(days=max(l["lead_time_days"] for l in sl))
        cur = conn.execute("INSERT INTO purchase_orders (company_id, requisition_id, supplier_id, number, status, "
                           "expected_date, total) VALUES (?,?,?,?,?,?,?)",
                           (req["company_id"], req["id"], supplier_id, next_number(conn, "purchase_orders", "PO"),
                            "ISSUED", expected.isoformat(), s(total)))
        for l in sl:
            conn.execute("INSERT INTO po_lines (po_id, product_id, quantity, unit_price, gst_rate) VALUES (?,?,?,?,?)",
                         (cur.lastrowid, l["product_id"], l["quantity"], l["unit_price"], l["gst_rate"]))
        po_ids.append(cur.lastrowid)
    audit.log(conn, req["company_id"], "SYSTEM", "approval", "PO_GENERATED", "requisition", req["id"],
              {"purchase_order_ids": po_ids, "budget_committed": req["total"]})
    return po_ids


def list_pos(conn, company_id: int) -> list[dict]:
    return fetch_all(conn, "SELECT po.*, sp.name AS supplier_name, r.number AS requisition_number "
                           "FROM purchase_orders po JOIN suppliers sp ON sp.id=po.supplier_id "
                           "JOIN requisitions r ON r.id=po.requisition_id WHERE po.company_id=? ORDER BY po.id DESC",
                     (company_id,))


def po_lines_with_receipts(conn, po_id: int) -> list[dict]:
    """ordered / received / damaged / accepted / backorder per PO line."""
    lines = fetch_all(conn,
                      "SELECT pl.*, p.name, p.sku, "
                      "COALESCE((SELECT SUM(received_qty) FROM grn_lines WHERE po_line_id=pl.id),0) AS received, "
                      "COALESCE((SELECT SUM(damaged_qty)  FROM grn_lines WHERE po_line_id=pl.id),0) AS damaged "
                      "FROM po_lines pl JOIN products p ON p.id=pl.product_id WHERE pl.po_id=?", (po_id,))
    for l in lines:
        l["accepted"] = l["received"] - l["damaged"]
        l["backorder"] = max(l["quantity"] - l["accepted"], 0)
    return lines


def get_po(conn, company_id: int, po_id: int) -> dict:
    po = fetch_one(conn, "SELECT po.*, sp.name AS supplier_name FROM purchase_orders po "
                         "JOIN suppliers sp ON sp.id=po.supplier_id WHERE po.id=? AND po.company_id=?",
                   (po_id, company_id))
    if not po:
        raise NotFound("Purchase order not found")
    po["lines"] = po_lines_with_receipts(conn, po_id)
    po["grns"] = fetch_all(conn, "SELECT g.*, u.name AS received_by_name FROM grns g JOIN users u ON u.id=g.received_by "
                                 "WHERE g.po_id=? ORDER BY g.id", (po_id,))
    return po


def record_grn(conn, user, po_id: int, lines: list[dict], notes: str) -> int:
    """Must run inside db.transaction()."""
    po = get_po(conn, user.company_id, po_id)
    if po["status"] == "RECEIVED":
        raise BusinessError("Purchase order is already fully received")
    by_id = {l["id"]: l for l in po["lines"]}
    for gl in lines:
        pl = by_id.get(gl["po_line_id"])
        if not pl:
            raise BusinessError(f"PO line {gl['po_line_id']} does not belong to this PO")
        if gl["received_qty"] - gl["damaged_qty"] > pl["backorder"]:
            raise BusinessError(f"{pl['name']}: accepted quantity exceeds outstanding quantity {pl['backorder']}")

    cur = conn.execute("INSERT INTO grns (company_id, po_id, number, received_by, notes) VALUES (?,?,?,?,?)",
                       (user.company_id, po_id, next_number(conn, "grns", "GRN"), user.id, notes))
    for gl in lines:
        conn.execute("INSERT INTO grn_lines (grn_id, po_line_id, received_qty, damaged_qty) VALUES (?,?,?,?)",
                     (cur.lastrowid, gl["po_line_id"], gl["received_qty"], gl["damaged_qty"]))
        accepted = gl["received_qty"] - gl["damaged_qty"]
        conn.execute("UPDATE inventory SET on_hand = on_hand + ? WHERE company_id=? AND product_id=?",
                     (accepted, user.company_id, by_id[gl["po_line_id"]]["product_id"]))

    after = po_lines_with_receipts(conn, po_id)
    status = "RECEIVED" if all(l["backorder"] == 0 for l in after) else "PARTIALLY_RECEIVED"
    conn.execute("UPDATE purchase_orders SET status=? WHERE id=?", (status, po_id))
    audit.log_user(conn, user, "GRN_RECORDED", "purchase_order", po_id,
                   {"grn_id": cur.lastrowid, "lines": lines, "po_status": status})
    return cur.lastrowid
