"""Budgets, approval matrix, company inventory, audit log and notifications."""
from fastapi import APIRouter, Depends

from .. import audit
from ..db import fetch_all, fetch_one, get_db, transaction
from ..errors import NotFound
from ..models import BudgetSet, InventorySet, MatrixUpdate
from ..security import CurrentUser, get_current_user, require_roles
from ..services import approval, budget

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/budgets")
def list_budgets(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"fiscal_year": budget.fiscal_year(), "budgets": budget.list_all(conn, user.company_id)}


@router.put("/budgets")
def set_budget(body: BudgetSet, conn=Depends(get_db), user: CurrentUser = Depends(require_roles("admin", "finance"))):
    with transaction(conn):
        budget.upsert(conn, user.company_id, body.cost_center, body.amount)
        audit.log_user(conn, user, "BUDGET_SET", "budget", body.cost_center, {"amount": body.amount})
    return list_budgets(conn, user)


@router.get("/approval-matrix")
def get_matrix(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return approval.get_matrix(conn, user.company_id)


@router.put("/approval-matrix")
def set_matrix(body: MatrixUpdate, conn=Depends(get_db), user: CurrentUser = Depends(require_roles("admin"))):
    with transaction(conn):
        approval.set_matrix(conn, user.company_id, [lv.model_dump() for lv in body.levels])
        audit.log_user(conn, user, "APPROVAL_MATRIX_SET", "approval_matrix", None, body.model_dump())
    return approval.get_matrix(conn, user.company_id)


@router.get("/inventory")
def list_inventory(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return fetch_all(conn, "SELECT i.*, p.name, p.sku FROM inventory i JOIN products p ON p.id=i.product_id "
                           "WHERE i.company_id=? ORDER BY p.name", (user.company_id,))


@router.put("/inventory/{product_id}")
def set_inventory(product_id: int, body: InventorySet, conn=Depends(get_db),
                  user: CurrentUser = Depends(require_roles("procurement_manager", "admin"))):
    with transaction(conn):
        if not fetch_one(conn, "SELECT 1 FROM price_tiers WHERE company_id=? AND product_id=?",
                         (user.company_id, product_id)):
            raise NotFound("Product is not in your contract catalogue")
        conn.execute("INSERT INTO inventory (company_id, product_id, on_hand, reorder_level, reorder_qty, cost_center) "
                     "VALUES (?,?,?,?,?,?) ON CONFLICT(company_id, product_id) DO UPDATE SET on_hand=excluded.on_hand, "
                     "reorder_level=excluded.reorder_level, reorder_qty=excluded.reorder_qty, "
                     "cost_center=excluded.cost_center",
                     (user.company_id, product_id, body.on_hand, body.reorder_level, body.reorder_qty, body.cost_center))
        audit.log_user(conn, user, "INVENTORY_SET", "product", product_id, body.model_dump())
    return {"ok": True}


@router.get("/audit")
def audit_log(limit: int = 200, conn=Depends(get_db),
              user: CurrentUser = Depends(require_roles("admin", "finance", "procurement_manager"))):
    return fetch_all(conn, "SELECT * FROM audit_log WHERE company_id=? ORDER BY id DESC LIMIT ?",
                     (user.company_id, min(max(limit, 1), 1000)))


@router.get("/notifications")
def notifications(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return fetch_all(conn, "SELECT * FROM notifications WHERE company_id=? AND role=? ORDER BY id DESC LIMIT 50",
                     (user.company_id, user.role))
