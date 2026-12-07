"""Purchase orders, goods receipt notes (GRN) and backorders."""
from fastapi import APIRouter, Depends

from ..db import get_db, transaction
from ..models import GRNCreate
from ..security import CurrentUser, get_current_user, require_roles
from ..services import orders

router = APIRouter(prefix="/api/purchase-orders", tags=["purchase orders & GRN"])


@router.get("")
def list_pos(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return orders.list_pos(conn, user.company_id)


@router.get("/{po_id}")
def get_po(po_id: int, conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return orders.get_po(conn, user.company_id, po_id)


@router.post("/{po_id}/grn")
def record_grn(po_id: int, body: GRNCreate, conn=Depends(get_db),
               user: CurrentUser = Depends(require_roles("buyer", "procurement_manager"))):
    with transaction(conn):
        grn_id = orders.record_grn(conn, user, po_id, [l.model_dump() for l in body.lines], body.notes)
    return {"grn_id": grn_id, "purchase_order": orders.get_po(conn, user.company_id, po_id)}
