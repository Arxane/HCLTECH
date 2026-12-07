"""Contract pricing, volume tiers and GST — all in Decimal."""
import json

from ..db import fetch_all, fetch_one
from ..errors import BusinessError
from ..money import D, q, s


def unit_price(conn, company_id: int, product_id: int, qty: int):
    """Highest tier whose min_qty <= qty. None if the company has no contract price."""
    r = fetch_one(conn,
                  "SELECT unit_price FROM price_tiers WHERE company_id=? AND product_id=? AND min_qty<=? "
                  "ORDER BY min_qty DESC LIMIT 1", (company_id, product_id, qty))
    return D(r["unit_price"]) if r else None


def catalogue(conn, company_id: int, search: str = "", category: str = "") -> list[dict]:
    """Products that have a contract price for this company, with their tiers."""
    sql = ("SELECT p.*, sp.name AS supplier_name FROM products p JOIN suppliers sp ON sp.id = p.supplier_id "
           "WHERE p.id IN (SELECT product_id FROM price_tiers WHERE company_id=?)")
    params: list = [company_id]
    if search:
        sql += " AND (p.name LIKE ? OR p.specs LIKE ? OR p.category LIKE ? OR p.sku LIKE ?)"
        params += [f"%{search}%"] * 4
    if category:
        sql += " AND p.category = ?"
        params.append(category)
    products = fetch_all(conn, sql + " ORDER BY p.category, p.name", params)
    for p in products:
        p["specs"] = json.loads(p["specs"])
        p["tiers"] = fetch_all(conn, "SELECT min_qty, unit_price FROM price_tiers WHERE company_id=? AND product_id=? "
                                     "ORDER BY min_qty", (company_id, p["id"]))
    return products


def price_line(conn, company_id: int, product_id: int, qty: int) -> dict:
    p = fetch_one(conn, "SELECT id, name, sku, supplier_id, gst_rate, stock_qty, lead_time_days FROM products WHERE id=?",
                  (product_id,))
    price = unit_price(conn, company_id, product_id, qty) if p else None
    if price is None:
        raise BusinessError(f"Product {product_id} is not in your contract catalogue")
    subtotal = q(price * qty)
    gst = q(subtotal * D(p["gst_rate"]) / 100)
    return {
        "product_id": p["id"], "name": p["name"], "sku": p["sku"], "supplier_id": p["supplier_id"],
        "quantity": qty, "unit_price": s(price), "gst_rate": p["gst_rate"],
        "line_subtotal": s(subtotal), "line_gst": s(gst), "line_total": s(subtotal + gst),
        "stock_qty": p["stock_qty"], "lead_time_days": p["lead_time_days"],
        "in_stock": p["stock_qty"] >= qty,
    }


def price_lines(conn, company_id: int, items: list[tuple[int, int]]) -> dict:
    """items = [(product_id, quantity)] -> priced lines and totals."""
    lines = [price_line(conn, company_id, pid, qty) for pid, qty in items]
    subtotal = sum((D(l["line_subtotal"]) for l in lines), D(0))
    gst = sum((D(l["line_gst"]) for l in lines), D(0))
    return {"lines": lines, "subtotal": s(subtotal), "gst_total": s(gst), "total": s(subtotal + gst)}
