"""Registration, login, sessions, role checks and multi-tenant data isolation."""
from tests.helpers import ApiTestCase

VALID = {"company_name": "Acme Tools Pvt Ltd", "gstin": "24AAACA1111A1Z9", "pan": "AAACA1111A",
         "admin_name": "Acme Admin", "admin_email": "admin@acme.example", "admin_password": "Password@123"}


class RegistrationTests(ApiTestCase):
    def test_register_valid_company_creates_admin_and_default_matrix(self):
        self.call("POST", "/api/auth/register-company", json=VALID)
        h = "admin@acme.example"
        self.assertEqual(self.call("GET", "/api/auth/me", h)["role"], "admin")
        self.assertEqual([m["role"] for m in self.call("GET", "/api/approval-matrix", h)],
                         ["approver", "procurement_manager", "finance"])
        self.assertEqual(self.call("GET", "/api/catalogue", h), [])          # no contract prices yet

    def test_invalid_tax_ids_rejected(self):
        for change in ({"pan": "AAAC1111A"},                                  # bad PAN format
                       {"gstin": "24AAACA1111A1X9"},                          # 14th char must be Z
                       {"gstin": "24BBBBB2222B1Z9"}):                         # GSTIN does not contain PAN
            self.call("POST", "/api/auth/register-company", json={**VALID, **change, "admin_email": "x@y.example"},
                      expect=422)

    def test_duplicate_gstin_and_email_rejected(self):
        self.call("POST", "/api/auth/register-company", expect=409, json={
            **VALID, "gstin": "27AABCM1234A1Z5", "pan": "AABCM1234A", "admin_email": "new@z.example"})
        self.call("POST", "/api/auth/register-company", expect=409, json={
            **VALID, "gstin": "24AAACB2222B1Z1", "pan": "AAACB2222B", "admin_email": "buyer@meridian.example"})

    def test_weak_password_and_bad_email_rejected(self):
        self.call("POST", "/api/auth/register-company", expect=422, json={**VALID, "admin_password": "short"})
        self.call("POST", "/api/auth/register-company", expect=422, json={**VALID, "admin_email": "not-an-email"})


class SessionTests(ApiTestCase):
    def test_wrong_password_missing_and_bad_token(self):
        self.call("POST", "/api/auth/login", json={"email": "buyer@meridian.example", "password": "nope"}, expect=401)
        self.assertEqual(self.client.get("/api/requisitions").status_code, 401)
        self.assertEqual(self.client.get("/api/requisitions", headers={"Authorization": "Bearer junk"}).status_code, 401)

    def test_logout_invalidates_token(self):
        token = self.call("POST", "/api/auth/login", json={"email": "finance@meridian.example",
                                                          "password": "Password@123"})["token"]
        h = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.post("/api/auth/logout", headers=h).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=h).status_code, 401)

    def test_admin_creates_and_deactivates_user(self):
        u = self.call("POST", "/api/users", "admin", json={"name": "Temp Buyer", "email": "temp@meridian.example",
                                                           "password": "Password@123", "role": "buyer"})
        self.call("GET", "/api/catalogue", "temp@meridian.example")              # can log in and work
        self.call("POST", "/api/users", "admin", expect=409, json={"name": "Dup", "email": "temp@meridian.example",
                                                                   "password": "Password@123", "role": "buyer"})
        self.call("PATCH", f"/api/users/{u['id']}", "admin", json={"is_active": False})
        self.call("GET", "/api/catalogue", "temp@meridian.example", expect=401)  # existing session dies
        self.call("POST", "/api/auth/login", json={"email": "temp@meridian.example", "password": "Password@123"},
                  expect=401)


class RoleTests(ApiTestCase):
    def test_role_restrictions(self):
        forbidden = [
            ("GET", "/api/users", "buyer", None),
            ("POST", "/api/cart/items", "approver", {"product_id": 1, "quantity": 1}),
            ("POST", "/api/invoices/1/pay", "buyer", None),
            ("POST", "/api/invoices/1/match", "pm", None),
            ("PUT", "/api/budgets", "buyer", {"cost_center": "IT-OPS", "amount": "1"}),
            ("PUT", "/api/approval-matrix", "finance", {"levels": [{"level": 1, "role": "approver", "min_amount": "0"}]}),
            ("POST", "/api/ai/agents/run", "buyer", {}),
            ("POST", "/api/purchase-orders/1/grn", "finance",
             {"lines": [{"po_line_id": 1, "received_qty": 1, "damaged_qty": 0}]}),
            ("POST", "/api/approvals/1/decision", "buyer", {"decision": "APPROVE"}),
            ("GET", "/api/audit", "buyer", None),
        ]
        for method, path, who, body in forbidden:
            with self.subTest(path=path, who=who):
                self.call(method, path, who, expect=403, json=body)


class TenancyTests(ApiTestCase):
    NW = "buyer@northwind.example"
    NW_ADMIN = "admin@northwind.example"

    def test_other_company_records_are_invisible(self):
        for path in ("/api/requisitions/1", "/api/purchase-orders/1", "/api/invoices/1"):
            with self.subTest(path=path):
                self.call("GET", path, self.NW, expect=404)
        self.assertEqual(self.call("GET", "/api/requisitions", self.NW), [])
        self.assertEqual(self.call("GET", "/api/purchase-orders", self.NW), [])
        self.assertEqual(self.call("GET", "/api/invoices", self.NW), [])

    def test_other_company_cannot_act_on_records(self):
        self.call("POST", "/api/approvals/1/decision", self.NW_ADMIN, expect=404, json={"decision": "APPROVE"})
        self.call("POST", "/api/purchase-orders/1/grn", self.NW, expect=404,
                  json={"lines": [{"po_line_id": 1, "received_qty": 1, "damaged_qty": 0}]})

    def test_each_company_sees_only_its_contract_prices(self):
        nw = {p["sku"]: p for p in self.call("GET", "/api/catalogue", self.NW)}
        mer = {p["sku"]: p for p in self.call("GET", "/api/catalogue", "buyer")}
        self.assertEqual(len(nw), 3)
        self.assertEqual(len(mer), 10)
        self.assertEqual(nw["LAP-DL-5440"]["tiers"][0]["unit_price"], "66900.00")
        self.assertEqual(mer["LAP-DL-5440"]["tiers"][0]["unit_price"], "68500.00")
        # a Meridian-only product cannot be bought by Northwind
        self.call("POST", "/api/cart/items", self.NW, expect=400,
                  json={"product_id": self.pid("LAP-HP-840"), "quantity": 1})

    def test_budgets_audit_and_users_are_per_company(self):
        self.assertEqual([b["cost_center"] for b in self.call("GET", "/api/budgets", self.NW)["budgets"]], ["IT"])
        self.assertTrue(all(a["company_id"] == self.ids["northwind"] for a in self.call("GET", "/api/audit", self.NW_ADMIN)))
        emails = [u["email"] for u in self.call("GET", "/api/users", self.NW_ADMIN)]
        self.assertTrue(all(e.endswith("@northwind.example") for e in emails))
