"""Requisitions (from cart) and the approval workflow."""
from fastapi import APIRouter, Depends, Header

from .. import audit, idempotency
from ..db import fetch_all, get_db, transaction
from ..errors import BusinessError
from ..models import ApprovalDecision, RequisitionCreate
from ..security import CurrentUser, get_current_user, require_roles
from ..services import approval, decision_context, requisitions

router = APIRouter(prefix="/api", tags=["requisitions & approvals"])


@router.post("/requisitions")
def create_requisition(body: RequisitionCreate, idempotency_key: str | None = Header(None),
                       conn=Depends(get_db), user: CurrentUser = Depends(require_roles("buyer", "procurement_manager"))):
    saved = idempotency.get_saved(conn, user.company_id, idempotency_key, "create_requisition")
    if saved:
        return saved
    items = [(r["product_id"], r["quantity"])
             for r in fetch_all(conn, "SELECT product_id, quantity FROM cart_items WHERE user_id=?", (user.id,))]
    try:
        with transaction(conn):
            req_id = requisitions.create(conn, user.company_id, user.id, body.model_dump(), items)
            conn.execute("DELETE FROM cart_items WHERE user_id=?", (user.id,))
            audit.log_user(conn, user, "REQUISITION_CREATED", "requisition", req_id)
            result = requisitions.detail(conn, user.company_id, req_id)
            idempotency.save(conn, user.company_id, idempotency_key, "create_requisition", result)
    except BusinessError as e:
        # Budget exceeded (or other rule): request is blocked, record why.
        audit.log_user(conn, user, "REQUISITION_BLOCKED", "requisition", None,
                       {"reason": e.message, "cost_center": body.cost_center})
        raise
    return result


@router.get("/requisitions")
def list_requisitions(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return requisitions.list_for(conn, user)


@router.get("/requisitions/{req_id}")
def get_requisition(req_id: int, conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    req = requisitions.detail(conn, user.company_id, req_id)
    if user.role == "buyer" and req["buyer_id"] != user.id:
        raise BusinessError("Not your requisition", 403)
    return req


@router.get("/approvals/pending")
def pending_approvals(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return approval.pending_for(conn, user)


@router.get("/approvals/{req_id}/context")
def decision_info(req_id: int, conn=Depends(get_db),
                  user: CurrentUser = Depends(require_roles("approver", "finance", "procurement_manager", "admin"))):
    """Everything an approver should see before deciding (read-only)."""
    return decision_context.build(conn, user, req_id)


@router.post("/approvals/{req_id}/decision")
def decide(req_id: int, body: ApprovalDecision, conn=Depends(get_db),
           user: CurrentUser = Depends(require_roles("approver", "finance", "procurement_manager", "admin"))):
    with transaction(conn):
        return approval.decide(conn, user, req_id, body.decision, body.comment)
