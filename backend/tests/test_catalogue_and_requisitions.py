"""Pricing tiers, GST, cart, requisition validation, budget blocking, idempotency."""
import uuid

from tests.helpers import ApiTestCase


class PricingTests(ApiTestCase):
    def test_volume_tier_boundary(self):
        self.fill_cart("buyer", [("LAP-LN-E14", 19)])
        self.assertEqual(self.call("GET", "/api/cart", "buyer")["lines"][0]["unit_price"], "48900.00")
        self.fill_cart("buyer", [("LAP-LN-E14", 20)])                  # 20+ tier
        self.assertEqual(self.call("GET", "/api/cart", "buyer")["lines"][0]["unit_price"], "46500.00")

    def test_gst_and_totals_in_decimal(self):
        self.fill_cart("buyer", [("PAP-A4-500", 3), ("PEN-BL-50", 1)])
        cart = self.call("GET", "/api/cart", "buyer")
        paper = next(l for l in cart["lines"] if l["sku"] == "PAP-A4-500")
        self.assertEqual((paper["line_subtotal"], paper["line_gst"], paper["line_total"]), ("795.00", "95.40", "890.40"))
        self.assertEqual((cart["subtotal"], cart["gst_total"], cart["total"]), ("1105.00", "151.20", "1256.20"))

    def test_cart_quantity_validation_and_remove(self):
        self.call("POST", "/api/cart/items", "buyer", expect=422, json={"product_id": self.pid("PEN-BL-50"), "quantity": 0})
        self.fill_cart("buyer", [("PEN-BL-50", 2)])
        self.call("DELETE", f"/api/cart/items/{self.pid('PEN-BL-50')}", "buyer")
        self.assertEqual(self.call("GET", "/api/cart", "buyer")["lines"], [])

    def test_catalogue_search_and_filter(self):
        self.assertEqual({p["sku"] for p in self.call("GET", "/api/catalogue?q=laptop", "buyer")},
                         {"LAP-DL-5440", "LAP-HP-840", "LAP-LN-E14"})
        self.assertTrue(all(p["category"] == "Facilities"
                            for p in self.call("GET", "/api/catalogue?category=Facilities", "buyer")))

    def test_contract_price_update(self):
        pid = self.pid("WTR-DSP-HC")
        self.call("PUT", f"/api/catalogue/{pid}/prices", "pm", expect=422,
                  json={"tiers": [{"min_qty": 5, "unit_price": "100.00"}]})        # no base tier
        self.call("PUT", f"/api/catalogue/{pid}/prices", "pm", expect=422,
                  json={"tiers": [{"min_qty": 1, "unit_price": "10.555"}]})        # > 2 decimals
        self.call("PUT", f"/api/catalogue/{pid}/prices", "pm",
                  json={"tiers": [{"min_qty": 1, "unit_price": "11000.00"}, {"min_qty": 5, "unit_price": "10500.00"}]})
        tiers = next(p for p in self.call("GET", "/api/catalogue", "buyer") if p["id"] == pid)["tiers"]
        self.assertEqual([t["unit_price"] for t in tiers], ["11000.00", "10500.00"])


class RequisitionTests(ApiTestCase):
    def body(self, **kw):
        return {"cost_center": "IT-OPS", "delivery_location": "Pune", "required_date": self.future(),
                "justification": "Valid justification", **kw}

    def test_empty_cart_rejected(self):
        self.fill_cart("buyer", [])
        self.call("POST", "/api/requisitions", "buyer", expect=400, json=self.body())

    def test_field_validation(self):
        self.fill_cart("buyer", [("PEN-BL-50", 1)])
        self.call("POST", "/api/requisitions", "buyer", expect=422, json=self.body(required_date="2020-01-01"))
        self.call("POST", "/api/requisitions", "buyer", expect=422, json=self.body(justification="x"))
        self.call("POST", "/api/requisitions", "buyer", expect=422, json=self.body(cost_center=""))

    def test_budget_exceeded_is_blocked_and_audited(self):
        before = len(self.call("GET", "/api/requisitions", "buyer"))
        err = self.make_requisition([("LAP-LN-E14", 20)], cost_center="ADMIN", expect=400)
        self.assertIn("Budget exceeded", err["detail"])
        self.assertEqual(len(self.call("GET", "/api/requisitions", "buyer")), before)      # nothing saved
        self.assertEqual(len(self.call("GET", "/api/cart", "buyer")["lines"]), 1)          # cart kept
        self.assertIn("REQUISITION_BLOCKED", self.audit_actions())

    def test_unknown_cost_center_rejected(self):
        err = self.make_requisition([("PEN-BL-50", 1)], cost_center="NOPE", expect=400)
        self.assertIn("No budget", err["detail"])

    def test_success_clears_cart_and_snapshots_prices(self):
        req = self.make_requisition([("PEN-BL-50", 2)])
        self.assertEqual(req["status"], "PENDING_APPROVAL")
        self.assertEqual(req["lines"][0]["unit_price"], "310.00")
        self.assertEqual(self.call("GET", "/api/cart", "buyer")["lines"], [])

    def test_idempotency_key_prevents_duplicates(self):
        key = str(uuid.uuid4())
        first = self.make_requisition([("PEN-BL-50", 1)], key=key)
        count = len(self.call("GET", "/api/requisitions", "buyer"))
        self.fill_cart("buyer", [("PEN-BL-50", 1)])
        second = self.call("POST", "/api/requisitions", "buyer", key=key, json=self.body())
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.call("GET", "/api/requisitions", "buyer")), count)

    def test_buyer_sees_only_own_requisitions(self):
        pm_req = self.make_requisition([("PEN-BL-50", 1)], who="pm")
        self.assertNotIn(pm_req["id"], [r["id"] for r in self.call("GET", "/api/requisitions", "buyer")])
        self.call("GET", f"/api/requisitions/{pm_req['id']}", "buyer", expect=403)
        self.assertIn(pm_req["id"], [r["id"] for r in self.call("GET", "/api/requisitions", "approver")])

    def test_approval_levels_follow_matrix(self):
        cases = [([("PEN-BL-50", 1)], ["approver"]),                                         # ₹365.80
                 ([("LAP-HP-840", 1)], ["approver", "procurement_manager"]),                 # ₹1.32 lakh
                 ([("LAP-HP-840", 5)], ["approver", "procurement_manager", "finance"])]      # ₹6.6 lakh
        for items, roles in cases:
            with self.subTest(items=items):
                req = self.make_requisition(items)
                self.assertEqual([a["role"] for a in req["approvals"]], roles)
