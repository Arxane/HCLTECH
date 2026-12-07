"""Requisition creation: price lines -> budget check -> approval chain."""
from ..db import fetch_all, fetch_one, next_number
from ..errors import BusinessError, NotFound
from . import approval, budget, pricing


def create(conn, company_id: int, buyer_id: int, header: dict, items: list[tuple[int, int]]) -> int:
    """Must run inside db.transaction(). Raises BusinessError if the budget is exceeded
    (the request is blocked and nothing is saved)."""
    if not items:
        raise BusinessError("Cart is empty")
    priced = pricing.price_lines(conn, company_id, items)
    budget.check(conn, company_id, header["cost_center"], priced["total"])
    levels = approval.required_levels(conn, company_id, priced["total"])

    cur = conn.execute(
        "INSERT INTO requisitions (company_id, number, buyer_id, cost_center, delivery_location, required_date, "
        "justification, subtotal, gst_total, total, status, current_level) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (company_id, next_number(conn, "requisitions", "REQ"), buyer_id, header["cost_center"],
         header["delivery_location"], str(header["required_date"]), header["justification"],
         priced["subtotal"], priced["gst_total"], priced["total"], "PENDING_APPROVAL",
         levels[0]["level"] if levels else None))
    req_id = cur.lastrowid
    for l in priced["lines"]:
        conn.execute("INSERT INTO requisition_lines (requisition_id, product_id, quantity, unit_price, gst_rate, "
                     "line_subtotal, line_gst) VALUES (?,?,?,?,?,?,?)",
                     (req_id, l["product_id"], l["quantity"], l["unit_price"], l["gst_rate"],
                      l["line_subtotal"], l["line_gst"]))
    for lv in levels:
        conn.execute("INSERT INTO approvals (requisition_id, level, role) VALUES (?,?,?)",
                     (req_id, lv["level"], lv["role"]))
    if not levels:                       # empty matrix -> nothing to approve
        approval.finalize(conn, get(conn, company_id, req_id))
    return req_id


def get(conn, company_id: int, req_id: int) -> dict:
    req = fetch_one(conn, "SELECT r.*, u.name AS buyer_name FROM requisitions r JOIN users u ON u.id=r.buyer_id "
                          "WHERE r.id=? AND r.company_id=?", (req_id, company_id))
    if not req:
        raise NotFound("Requisition not found")
    return req


def detail(conn, company_id: int, req_id: int) -> dict:
    req = get(conn, company_id, req_id)
    req["lines"] = fetch_all(conn, "SELECT rl.*, p.name, p.sku FROM requisition_lines rl "
                                   "JOIN products p ON p.id=rl.product_id WHERE rl.requisition_id=?", (req_id,))
    req["approvals"] = fetch_all(conn, "SELECT a.*, u.name AS decided_by_name FROM approvals a "
                                       "LEFT JOIN users u ON u.id=a.decided_by WHERE a.requisition_id=? ORDER BY level",
                                 (req_id,))
    req["purchase_orders"] = fetch_all(conn, "SELECT id, number, status, total FROM purchase_orders "
                                             "WHERE requisition_id=?", (req_id,))
    return req


def list_for(conn, user) -> list[dict]:
    sql = "SELECT r.*, u.name AS buyer_name FROM requisitions r JOIN users u ON u.id=r.buyer_id WHERE r.company_id=?"
    params: list = [user.company_id]
    if user.role == "buyer":                 # buyers only see their own
        sql += " AND r.buyer_id=?"
        params.append(user.id)
    return fetch_all(conn, sql + " ORDER BY r.id DESC", params)
