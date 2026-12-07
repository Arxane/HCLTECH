"""Idempotency for create/pay endpoints.

The client sends an `Idempotency-Key` header. The first response is stored;
a retry with the same key returns the stored response instead of repeating
the operation (no duplicate requisitions, invoices or payments).
"""
import json

from .db import fetch_one


def get_saved(conn, company_id: int, key: str | None, endpoint: str):
    if not key:
        return None
    row = fetch_one(conn, "SELECT response FROM idempotency_keys WHERE company_id=? AND key=? AND endpoint=?",
                    (company_id, key, endpoint))
    return json.loads(row["response"]) if row else None


def save(conn, company_id: int, key: str | None, endpoint: str, response) -> None:
    """Call inside the same transaction as the operation itself."""
    if key:
        conn.execute("INSERT INTO idempotency_keys (company_id, key, endpoint, response) VALUES (?,?,?,?)",
                     (company_id, key, endpoint, json.dumps(response, default=str)))
