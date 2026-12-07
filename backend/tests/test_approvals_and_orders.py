"""Approval workflow, PO generation with atomic budget commit, GRN and backorders."""
from decimal import Decimal

from tests.helpers import ApiTestCase


class ApprovalTests(ApiTestCase):
    def budget(self, cc):
        return next(b for b in self.call("GET", "/api/budgets", "finance")["budgets"] if b["cost_center"] == cc)

    def test_wrong_role_cannot_decide_current_level(self):
        req = self.make_requisition([("LAP-HP-840", 1)])
        self.call("POST", f"/api/approvals/{req['id']}/decision", "pm", expect=403, json={"decision": "APPROVE"})
        self.call("POST", f"/api/approvals/{req['id']}/decision", "finance", expect=403, json={"decision": "APPROVE"})

    def test_requester_cannot_approve_own_requisition(self):
        req = self.make_requisition([("LAP-HP-840", 1)], who="pm")        # level 2 belongs to pm
        self.call("POST", f"/api/approvals/{req['id']}/decision", "approver", json={"decision": "APPROVE"})
        err = self.call("POST", f"/api/approvals/{req['id']}/decision", "pm", expect=403, json={"decision": "APPROVE"})
        self.assertIn("own requisition", err["detail"])

    def test_inbox_shows_only_current_level_for_role(self):
        req = self.make_requisition([("LAP-HP-840", 1)])
        self.assertIn(req["id"], [r["id"] for r in self.call("GET", "/api/approvals/pending", "approver")])
        self.assertNotIn(req["id"], [r["id"] for r in self.call("GET", "/api/approvals/pending", "pm")])
        self.call("POST", f"/api/approvals/{req['id']}/decision", "approver", json={"decision": "APPROVE"})
        self.assertNotIn(req["id"], [r["id"] for r in self.call("GET", "/api/approvals/pending", "approver")])
        self.assertIn(req["id"], [r["id"] for r in self.call("GET", "/api/approvals/pending", "pm")])

    def test_reject_stops_flow_without_po_or_budget(self):
        committed = self.budget("IT-OPS")["committed"]
        req = self.make_requisition([("LAP-HP-840", 1)])
        res = self.call("POST", f"/api/approvals/{req['id']}/decision", "approver",
                        json={"decision": "REJECT", "comment": "not needed"})
        self.assertEqual(res["status"], "REJECTED")
        self.call("POST", f"/api/approvals/{req['id']}/decision", "approver", expect=400, json={"decision": "APPROVE"})
        detail = self.call("GET", f"/api/requisitions/{req['id']}", "buyer")
        self.assertEqual((detail["status"], detail["purchase_orders"]), ("REJECTED", []))
        self.assertEqual(self.budget("IT-OPS")["committed"], committed)

    def test_full_approval_commits_budget_and_creates_po_per_supplier(self):
        before = Decimal(self.budget("IT-OPS")["committed"])
        req = self.make_requisition([("PEN-BL-50", 1), ("KBD-LG-MK", 1)])    # OfficeMart + TechNova
        res = self.approve_all(req["id"])
        self.assertEqual(res["status"], "APPROVED")
        self.assertEqual(len(res["purchase_order_ids"]), 2)
        self.assertEqual(Decimal(self.budget("IT-OPS")["committed"]) - before, Decimal(req["total"]))
        pos = [self.call("GET", f"/api/purchase-orders/{i}", "buyer") for i in res["purchase_order_ids"]]
        self.assertEqual(sorted(len(p["lines"]) for p in pos), [1, 1])
        self.assertEqual(sum(Decimal(p["total"]) for p in pos), Decimal(req["total"]))
        self.assertIn("PO_GENERATED", self.audit_actions())

    def test_budget_rechecked_at_final_approval(self):
        self.call("PUT", "/api/budgets", "admin", json={"cost_center": "TEST-CC", "amount": "1000.00"})
        req = self.make_requisition([("PEN-BL-50", 1)], cost_center="TEST-CC")      # ₹365.80 fits
        self.call("PUT", "/api/budgets", "finance", json={"cost_center": "TEST-CC", "amount": "100.00"})
        res = self.call("POST", f"/api/approvals/{req['id']}/decision", "approver", json={"decision": "APPROVE"})
        self.assertEqual(res["status"], "BLOCKED")
        self.assertEqual(self.call("GET", f"/api/requisitions/{req['id']}", "buyer")["purchase_orders"], [])
        self.assertEqual(self.budget("TEST-CC")["committed"], "0.00")

    def test_budget_cannot_go_below_committed(self):
        self.call("PUT", "/api/budgets", "admin", json={"cost_center": "LOCK-CC", "amount": "1000.00"})
        self.approve_all(self.make_requisition([("PEN-BL-50", 1)], cost_center="LOCK-CC")["id"])
        self.call("PUT", "/api/budgets", "admin", expect=400, json={"cost_center": "LOCK-CC", "amount": "100.00"})

    def test_matrix_change_applies_to_new_requisitions(self):
        default = self.call("GET", "/api/approval-matrix", "admin")
        try:
            self.call("PUT", "/api/approval-matrix", "admin",
                      json={"levels": [{"level": 1, "role": "approver", "min_amount": "0"}]})
            req = self.make_requisition([("LAP-HP-840", 1)])
            self.assertEqual([a["role"] for a in req["approvals"]], ["approver"])
        finally:
            self.call("PUT", "/api/approval-matrix", "admin", json={"levels": default})


class GoodsReceiptTests(ApiTestCase):
    def inventory(self, sku):
        return next(i for i in self.call("GET", "/api/inventory", "buyer") if i["product_id"] == self.pid(sku))

    def test_partial_then_full_receipt_and_backorder(self):
        on_hand = self.inventory("PEN-BL-50")["on_hand"]
        po = self.make_po([("PEN-BL-50", 10)])
        self.assertEqual(po["status"], "ISSUED")
        po = self.grn(po, [(4, 1)])["purchase_order"]                 # 3 accepted
        line = po["lines"][0]
        self.assertEqual((po["status"], line["accepted"], line["damaged"], line["backorder"]),
                         ("PARTIALLY_RECEIVED", 3, 1, 7))
        self.assertEqual(self.inventory("PEN-BL-50")["on_hand"], on_hand + 3)
        po = self.grn(po, [(7, 0)])["purchase_order"]
        self.assertEqual((po["status"], po["lines"][0]["backorder"]), ("RECEIVED", 0))
        self.grn(po, [(1, 0)], expect=400)                             # already fully received

    def test_grn_validation(self):
        po = self.make_po([("PEN-BL-50", 5)])
        self.grn(po, [(6, 0)], expect=400)                             # more than outstanding
        self.grn(po, [(2, 3)], expect=422)                             # damaged > received
        self.grn(po, [(-1, 0)], expect=422)
        other = self.make_po([("PEN-BL-50", 1)])
        self.call("POST", f"/api/purchase-orders/{po['id']}/grn", "buyer", expect=400,
                  json={"lines": [{"po_line_id": other["lines"][0]["id"], "received_qty": 1, "damaged_qty": 0}]})

    def test_damaged_goods_stay_on_backorder(self):
        po = self.make_po([("PEN-BL-50", 2)])
        po = self.grn(po, [(2, 2)])["purchase_order"]                  # all damaged
        self.assertEqual((po["status"], po["lines"][0]["backorder"]), ("PARTIALLY_RECEIVED", 2))


class DecisionContextTests(ApiTestCase):
    """What an approver sees before deciding."""

    def ctx(self, req_id, who="approver", expect=200):
        return self.call("GET", f"/api/approvals/{req_id}/context", who, expect=expect)

    def messages(self, c, severity=None):
        return [w["message"] for w in c["warnings"] if severity in (None, w["severity"])]

    def test_budget_impact_and_competing_requests(self):
        self.call("PUT", "/api/budgets", "admin", json={"cost_center": "CTX-CC", "amount": "10000.00"})
        first = self.make_requisition([("PEN-BL-50", 1)], cost_center="CTX-CC")          # 365.80
        self.make_requisition([("PEN-BL-50", 2)], cost_center="CTX-CC")                   # 731.60 competing
        b = self.ctx(first["id"])["budget"]
        self.assertEqual((b["available"], b["this_requisition"], b["available_after"]), ("10000.00", "365.80", "9634.20"))
        self.assertEqual((b["other_pending_count"], b["other_pending_total"]), (1, "731.60"))
        self.assertEqual(b["available_after_all_pending"], "8902.60")
        self.assertEqual((b["utilisation_now_pct"], b["utilisation_after_pct"]), ("0.00", "3.66"))

        self.call("PUT", "/api/budgets", "admin", json={"cost_center": "CTX-CC", "amount": "800.00"})
        self.assertTrue(any("other pending" in m for m in self.messages(self.ctx(first["id"]), "warning")))
        self.call("PUT", "/api/budgets", "admin", json={"cost_center": "CTX-CC", "amount": "300.00"})
        c = self.ctx(first["id"])
        self.assertEqual(c["warnings"][0]["severity"], "critical")                        # critical sorted first
        self.assertIn("Not enough budget", c["warnings"][0]["message"])

    def test_price_stock_delivery_and_duplicate_warnings(self):
        water = self.make_requisition([("WTR-DSP-HC", 20)])                 # supplier stock is 15
        self.assertTrue(any("supplier has only 15" in m for m in self.messages(self.ctx(water["id"]))))

        self.fill_cart("buyer", [("CHR-ERG-01", 1)])                         # lead time 10 days
        chair = self.call("POST", "/api/requisitions", "buyer", json={
            "cost_center": "IT-OPS", "delivery_location": "Pune", "required_date": self.future(3),
            "justification": "Urgent chair replacement"})
        self.call("PUT", f"/api/catalogue/{self.pid('CHR-ERG-01')}/prices", "pm",
                  json={"tiers": [{"min_qty": 1, "unit_price": "15000.00"}]})
        dup = self.make_requisition([("CHR-ERG-01", 2)])
        c = self.ctx(chair["id"])
        msgs = " | ".join(self.messages(c))
        self.assertIn("contract price is now 15000.00", msgs)
        self.assertIn("is after the required date", msgs)
        self.assertIn(dup["number"], msgs)                                   # possible duplicate
        line = c["lines"][0]
        self.assertEqual((line["requested_unit_price"], line["current_unit_price"]), ("14500.00", "15000.00"))
        self.assertEqual(line["possible_duplicates"], [dup["number"]])

    def test_stock_on_hand_and_already_on_order(self):
        mon = self.make_requisition([("MON-DL-24", 1)])                     # seed PO: 10 ordered, 8 accepted
        line = self.ctx(mon["id"])["lines"][0]
        self.assertEqual((line["on_order"], line["bought_last_90_days"]), (2, 10))
        pens = self.make_requisition([("PEN-BL-50", 1)])
        c = self.ctx(pens["id"])
        self.assertEqual(c["lines"][0]["company_on_hand"], 30)
        self.assertTrue(any("already in company stock" in m for m in self.messages(c, "info")))

    def test_who_can_decide(self):
        req = self.make_requisition([("LAP-HP-840", 1)])                    # approver -> pm
        self.assertTrue(self.ctx(req["id"], "approver")["can_decide"])
        c = self.ctx(req["id"], "pm")
        self.assertFalse(c["can_decide"])
        self.assertIn("belongs to approver", c["cannot_decide_reason"])
        own = self.make_requisition([("PEN-BL-50", 1)], who="pm")
        self.call("POST", f"/api/approvals/{own['id']}/decision", "approver", json={"decision": "APPROVE"})
        self.assertFalse(self.ctx(own["id"], "admin")["can_decide"])        # approved -> nothing to decide
        self.assertEqual(self.ctx(req["id"])["requester"]["name"], "Bala Buyer")
        self.assertEqual(self.ctx(req["id"])["current_step"]["role"], "approver")

    def test_access_rules(self):
        req = self.make_requisition([("PEN-BL-50", 1)])
        self.ctx(req["id"], "buyer", expect=403)
        self.ctx(req["id"], "admin@northwind.example", expect=404)
        all_cc = [b["cost_center"] for b in self.ctx(req["id"])["all_budgets"]]
        self.assertIn("IT-OPS", all_cc)
        self.assertNotIn("IT", all_cc)                                      # Northwind's budget never shown
