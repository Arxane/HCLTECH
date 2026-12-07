"""Supplier invoices, three-way matching and sandbox payment (Finance)."""
from fastapi import APIRouter, Depends, Header

from .. import audit, idempotency
from ..db import get_db, transaction
from ..models import InvoiceCreate
from ..security import CurrentUser, get_current_user, require_roles
from ..services import matching

router = APIRouter(prefix="/api/invoices", tags=["invoices & payments"])
finance = require_roles("finance")


@router.get("")
def list_invoices(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return matching.list_invoices(conn, user.company_id)


@router.get("/{invoice_id}")
def get_invoice(invoice_id: int, conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return matching.get_invoice(conn, user.company_id, invoice_id)


@router.post("")
def create_invoice(body: InvoiceCreate, idempotency_key: str | None = Header(None),
                   conn=Depends(get_db), user: CurrentUser = Depends(finance)):
    saved = idempotency.get_saved(conn, user.company_id, idempotency_key, "create_invoice")
    if saved:
        return saved
    with transaction(conn):
        inv_id = matching.create_invoice(conn, user, body.model_dump())
        result = matching.get_invoice(conn, user.company_id, inv_id)
        idempotency.save(conn, user.company_id, idempotency_key, "create_invoice", result)
    return result


@router.post("/{invoice_id}/match")
def rematch(invoice_id: int, conn=Depends(get_db), user: CurrentUser = Depends(finance)):
    """Re-run three-way matching (e.g. after a further GRN was recorded)."""
    with transaction(conn):
        matching.get_invoice(conn, user.company_id, invoice_id)        # tenant check
        result = matching.three_way_match(conn, invoice_id)
        audit.log_user(conn, user, "INVOICE_REMATCHED", "invoice", invoice_id, {"matched": result["matched"]})
    return matching.get_invoice(conn, user.company_id, invoice_id)


@router.post("/{invoice_id}/pay")
def pay(invoice_id: int, idempotency_key: str | None = Header(None),
        conn=Depends(get_db), user: CurrentUser = Depends(finance)):
    saved = idempotency.get_saved(conn, user.company_id, idempotency_key, f"pay_{invoice_id}")
    if saved:
        return saved
    with transaction(conn):
        result = matching.pay(conn, user, invoice_id)
        idempotency.save(conn, user.company_id, idempotency_key, f"pay_{invoice_id}", result)
    return result
