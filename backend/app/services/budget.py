"""Departmental (cost-center) budgets for the current Indian fiscal year (Apr-Mar)."""
from datetime import date

from ..db import fetch_all, fetch_one
from ..errors import BusinessError
from ..money import D, s


def fiscal_year(today: date | None = None) -> str:
    today = today or date.today()
    start = today.year if today.month >= 4 else today.year - 1
    return f"FY{start}-{str(start + 1)[2:]}"


def get(conn, company_id: int, cost_center: str) -> dict | None:
    return fetch_one(conn, "SELECT * FROM budgets WHERE company_id=? AND cost_center=? AND fiscal_year=?",
                     (company_id, cost_center, fiscal_year()))


def available(budget: dict) -> D:
    return D(budget["amount"]) - D(budget["committed"])


def check(conn, company_id: int, cost_center: str, amount) -> dict:
    """Raise if the cost center has no budget or not enough available budget."""
    b = get(conn, company_id, cost_center)
    if not b:
        raise BusinessError(f"No budget defined for cost center '{cost_center}' in {fiscal_year()}")
    if D(amount) > available(b):
        raise BusinessError(f"Budget exceeded for '{cost_center}': requested {s(amount)}, "
                            f"available {s(available(b))}")
    return b


def commit(conn, company_id: int, cost_center: str, amount) -> None:
    """Must run inside db.transaction(): re-checks and commits atomically."""
    b = check(conn, company_id, cost_center, amount)
    conn.execute("UPDATE budgets SET committed=? WHERE id=?", (s(D(b["committed"]) + D(amount)), b["id"]))


def list_all(conn, company_id: int) -> list[dict]:
    rows = fetch_all(conn, "SELECT * FROM budgets WHERE company_id=? AND fiscal_year=? ORDER BY cost_center",
                     (company_id, fiscal_year()))
    for r in rows:
        r["available"] = s(available(r))
    return rows


def upsert(conn, company_id: int, cost_center: str, amount) -> None:
    b = get(conn, company_id, cost_center)
    if b:
        if D(amount) < D(b["committed"]):
            raise BusinessError("Budget cannot be lower than the already committed amount")
        conn.execute("UPDATE budgets SET amount=? WHERE id=?", (s(amount), b["id"]))
    else:
        conn.execute("INSERT INTO budgets (company_id, cost_center, fiscal_year, amount) VALUES (?,?,?,?)",
                     (company_id, cost_center, fiscal_year(), s(amount)))
