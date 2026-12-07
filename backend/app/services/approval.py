"""Configurable approval matrix and the multi-level approval workflow."""
from datetime import datetime, timezone

from .. import audit
from ..db import fetch_all, fetch_one
from ..errors import BusinessError, Forbidden, NotFound
from ..money import D, s
from . import budget, orders

DEFAULT_MATRIX = [  # used for newly registered companies
    {"level": 1, "role": "approver", "min_amount": "0"},
    {"level": 2, "role": "procurement_manager", "min_amount": "50000"},
    {"level": 3, "role": "finance", "min_amount": "500000"},
]


def get_matrix(conn, company_id: int) -> list[dict]:
    return fetch_all(conn, "SELECT level, role, min_amount FROM approval_matrix WHERE company_id=? ORDER BY level",
                     (company_id,))


def set_matrix(conn, company_id: int, levels: list[dict]) -> None:
    conn.execute("DELETE FROM approval_matrix WHERE company_id=?", (company_id,))
    for lv in levels:
        conn.execute("INSERT INTO approval_matrix (company_id, level, role, min_amount) VALUES (?,?,?,?)",
                     (company_id, lv["level"], lv["role"], s(lv["min_amount"])))


def required_levels(conn, company_id: int, total) -> list[dict]:
    """All matrix levels whose threshold the requisition total reaches."""
    return [lv for lv in get_matrix(conn, company_id) if D(total) >= D(lv["min_amount"])]


def pending_for(conn, user) -> list[dict]:
    """Requisitions waiting at a level owned by the user's role."""
    return fetch_all(conn,
                     "SELECT r.*, u.name AS buyer_name, a.level AS step_level FROM requisitions r "
                     "JOIN approvals a ON a.requisition_id=r.id AND a.level=r.current_level AND a.status='PENDING' "
                     "JOIN users u ON u.id=r.buyer_id "
                     "WHERE r.company_id=? AND r.status='PENDING_APPROVAL' AND a.role=? ORDER BY r.id",
                     (user.company_id, user.role))


def decide(conn, user, req_id: int, decision: str, comment: str) -> dict:
    """Must run inside db.transaction()."""
    req = fetch_one(conn, "SELECT * FROM requisitions WHERE id=? AND company_id=?", (req_id, user.company_id))
    if not req:
        raise NotFound("Requisition not found")
    if req["status"] != "PENDING_APPROVAL":
        raise BusinessError(f"Requisition is already {req['status']}")
    step = fetch_one(conn, "SELECT * FROM approvals WHERE requisition_id=? AND level=? AND status='PENDING'",
                     (req_id, req["current_level"]))
    if not step or step["role"] != user.role:
        raise Forbidden("This approval step is not assigned to your role")
    if req["buyer_id"] == user.id:
        raise Forbidden("You cannot approve your own requisition")

    status = "APPROVED" if decision == "APPROVE" else "REJECTED"
    conn.execute("UPDATE approvals SET status=?, decided_by=?, comment=?, decided_at=? WHERE id=?",
                 (status, user.id, comment, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), step["id"]))
    audit.log_user(conn, user, f"APPROVAL_{status}", "requisition", req_id, {"level": step["level"], "comment": comment})

    if status == "REJECTED":
        conn.execute("UPDATE requisitions SET status='REJECTED', current_level=NULL WHERE id=?", (req_id,))
        return {"status": "REJECTED"}

    nxt = fetch_one(conn, "SELECT level FROM approvals WHERE requisition_id=? AND status='PENDING' AND level>? "
                          "ORDER BY level LIMIT 1", (req_id, step["level"]))
    if nxt:
        conn.execute("UPDATE requisitions SET current_level=? WHERE id=?", (nxt["level"], req_id))
        return {"status": "PENDING_APPROVAL", "next_level": nxt["level"]}
    return finalize(conn, req)


def finalize(conn, req: dict) -> dict:
    """Final approval: re-check budget, commit it and generate POs — all in the caller's transaction."""
    try:
        budget.check(conn, req["company_id"], req["cost_center"], req["total"])
    except BusinessError as e:
        conn.execute("UPDATE requisitions SET status='BLOCKED', current_level=NULL WHERE id=?", (req["id"],))
        audit.log(conn, req["company_id"], "SYSTEM", "approval", "REQUISITION_BLOCKED", "requisition", req["id"],
                  {"reason": e.message})
        return {"status": "BLOCKED", "reason": e.message}
    conn.execute("UPDATE requisitions SET status='APPROVED', current_level=NULL WHERE id=?", (req["id"],))
    po_ids = orders.generate_pos(conn, req)
    return {"status": "APPROVED", "purchase_order_ids": po_ids}
