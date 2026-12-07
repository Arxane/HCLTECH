"""Company-specific contract catalogue and the shopping cart."""
from fastapi import APIRouter, Depends

from .. import audit
from ..db import fetch_all, fetch_one, get_db, transaction
from ..errors import NotFound
from ..models import CartItemSet, PriceTiersUpdate
from ..money import s
from ..security import CurrentUser, get_current_user, require_roles
from ..services import pricing

router = APIRouter(prefix="/api", tags=["catalogue & cart"])


@router.get("/catalogue")
def get_catalogue(q: str = "", category: str = "", conn=Depends(get_db),
                  user: CurrentUser = Depends(get_current_user)):
    return pricing.catalogue(conn, user.company_id, q.strip()[:100], category)


@router.get("/products")
def all_products(conn=Depends(get_db), _: CurrentUser = Depends(require_roles("procurement_manager", "admin"))):
    """All supplier products (to pick ones to put under contract)."""
    return fetch_all(conn, "SELECT p.id, p.sku, p.name, p.category, sp.name AS supplier_name FROM products p "
                           "JOIN suppliers sp ON sp.id=p.supplier_id ORDER BY p.category, p.name")


@router.put("/catalogue/{product_id}/prices")
def set_prices(product_id: int, body: PriceTiersUpdate, conn=Depends(get_db),
               user: CurrentUser = Depends(require_roles("procurement_manager", "admin"))):
    with transaction(conn):
        if not fetch_one(conn, "SELECT id FROM products WHERE id=?", (product_id,)):
            raise NotFound("Product not found")
        conn.execute("DELETE FROM price_tiers WHERE company_id=? AND product_id=?", (user.company_id, product_id))
        for t in body.tiers:
            conn.execute("INSERT INTO price_tiers (company_id, product_id, min_qty, unit_price) VALUES (?,?,?,?)",
                         (user.company_id, product_id, t.min_qty, s(t.unit_price)))
        audit.log_user(conn, user, "CONTRACT_PRICE_SET", "product", product_id, body.model_dump())
    return {"ok": True}


# ---------- Cart ----------
def _cart_items(conn, user) -> list[tuple[int, int]]:
    return [(r["product_id"], r["quantity"])
            for r in fetch_all(conn, "SELECT product_id, quantity FROM cart_items WHERE user_id=?", (user.id,))]


@router.get("/cart")
def get_cart(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Backend computes tier price, GST and totals for every line."""
    return pricing.price_lines(conn, user.company_id, _cart_items(conn, user))


@router.post("/cart/items")
def set_cart_item(body: CartItemSet, conn=Depends(get_db),
                  user: CurrentUser = Depends(require_roles("buyer", "procurement_manager"))):
    pricing.price_line(conn, user.company_id, body.product_id, body.quantity)   # validates contract product
    conn.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?,?,?) "
                 "ON CONFLICT(user_id, product_id) DO UPDATE SET quantity=excluded.quantity",
                 (user.id, body.product_id, body.quantity))
    return get_cart(conn, user)


@router.delete("/cart/items/{product_id}")
def remove_cart_item(product_id: int, conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    conn.execute("DELETE FROM cart_items WHERE user_id=? AND product_id=?", (user.id, product_id))
    return get_cart(conn, user)
