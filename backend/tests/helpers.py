"""Shared test fixtures: fresh seeded database per test class + API helpers."""
import shutil
import unittest
import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import seed
from app.config import settings
from app.db import connect, init_db
from app.main import app

ROLE_USER = {"approver": "approver", "procurement_manager": "pm", "finance": "finance", "admin": "admin"}


def reset_db(with_docs: bool = False) -> dict:
    for suffix in ("", "-wal", "-shm"):
        settings.DB_PATH.with_name(settings.DB_PATH.name + suffix).unlink(missing_ok=True)
    for d in (settings.FAISS_DIR, settings.DOCS_DIR):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
    init_db()
    conn = connect()
    try:
        ids = seed.seed_master_data(conn)
        seed.seed_transactions(conn, ids)
        if with_docs:
            seed.seed_documents(conn, ids)
    finally:
        conn.close()
    return ids


class ApiTestCase(unittest.TestCase):
    """Each test class gets a freshly seeded database. Tests inside a class share it,
    so every test creates the data it needs instead of relying on other tests."""
    with_docs = False

    @classmethod
    def setUpClass(cls):
        cls.ids = reset_db(cls.with_docs)
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls._tokens = {}

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    # ---------- helpers ----------
    def email(self, who: str) -> str:
        return who if "@" in who else f"{who}@meridian.example"

    def headers(self, who: str | None, extra: dict | None = None) -> dict:
        h = dict(extra or {})
        if who:
            if who not in self._tokens:
                r = self.client.post("/api/auth/login", json={"email": self.email(who), "password": seed.PASSWORD})
                self.assertEqual(r.status_code, 200, r.text)
                self._tokens[who] = r.json()["token"]
            h["Authorization"] = f"Bearer {self._tokens[who]}"
        return h

    def call(self, method: str, path: str, who: str | None = None, expect: int = 200,
             json=None, key: str | None = None, **kw):
        extra = {"Idempotency-Key": key} if key else None
        r = self.client.request(method, path, headers=self.headers(who, extra), json=json, **kw)
        self.assertEqual(r.status_code, expect, f"{method} {path} as {who}: {r.text}")
        return r.json()

    def pid(self, sku: str) -> int:
        return self.ids["products"][sku]

    def future(self, days: int = 10) -> str:
        return (date.today() + timedelta(days=days)).isoformat()

    def fill_cart(self, who: str, items: list[tuple[str, int]]):
        for line in self.call("GET", "/api/cart", who)["lines"]:
            self.call("DELETE", f"/api/cart/items/{line['product_id']}", who)
        for sku, qty in items:
            self.call("POST", "/api/cart/items", who, json={"product_id": self.pid(sku), "quantity": qty})

    def make_requisition(self, items, who="buyer", cost_center="IT-OPS", expect=200, key=None):
        self.fill_cart(who, items)
        return self.call("POST", "/api/requisitions", who, expect=expect, key=key, json={
            "cost_center": cost_center, "delivery_location": "Pune HQ",
            "required_date": self.future(), "justification": "Automated test requisition"})

    def approve_all(self, req_id: int) -> dict:
        """Approve every pending level with the user that owns the role."""
        result = {}
        while True:
            req = self.call("GET", f"/api/requisitions/{req_id}", "admin")
            if req["status"] != "PENDING_APPROVAL":
                return result
            step = next(a for a in req["approvals"] if a["level"] == req["current_level"])
            result = self.call("POST", f"/api/approvals/{req_id}/decision", ROLE_USER[step["role"]],
                               json={"decision": "APPROVE", "comment": "ok"})

    def make_po(self, items, cost_center="IT-OPS") -> dict:
        req = self.make_requisition(items, cost_center=cost_center)
        res = self.approve_all(req["id"])
        self.assertEqual(res["status"], "APPROVED", res)
        return self.call("GET", f"/api/purchase-orders/{res['purchase_order_ids'][0]}", "buyer")

    def grn(self, po: dict, qtys: list[tuple[int, int]], who="buyer", expect=200):
        lines = [{"po_line_id": l["id"], "received_qty": r, "damaged_qty": d} for l, (r, d) in zip(po["lines"], qtys)]
        return self.call("POST", f"/api/purchase-orders/{po['id']}/grn", who, expect=expect, json={"lines": lines})

    def invoice(self, po: dict, lines: list[tuple[int, str]], number: str | None = None, expect=200, key=None):
        return self.call("POST", "/api/invoices", "finance", expect=expect, key=key, json={
            "po_id": po["id"], "supplier_invoice_no": number or f"INV-{uuid.uuid4().hex[:8]}",
            "invoice_date": date.today().isoformat(),
            "lines": [{"po_line_id": l["id"], "quantity": q, "unit_price": p} for l, (q, p) in zip(po["lines"], lines)]})

    def audit_actions(self, who="admin") -> list[str]:
        return [a["action"] for a in self.call("GET", "/api/audit", who)]
