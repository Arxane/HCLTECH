"""Three-way matching (quantity and price tolerance), re-match, sandbox payment, idempotency."""
import uuid

from tests.helpers import ApiTestCase


class MatchingTests(ApiTestCase):
    def received_po(self, qty=10):
        po = self.make_po([("PEN-BL-50", qty)])
        return self.grn(po, [(qty, 0)])["purchase_order"]

    def test_exact_match(self):
        po = self.received_po()
        inv = self.invoice(po, [(10, "310.00")])
        self.assertEqual(inv["status"], "MATCHED")
        self.assertEqual((inv["subtotal"], inv["gst_total"], inv["total"]), ("3100.00", "558.00", "3658.00"))

    def test_price_tolerance_boundary(self):
        po = self.received_po()
        within = self.invoice(po, [(5, "316.00")])           # +1.94 % <= 2 %
        above = self.invoice(po, [(5, "317.00")])            # +2.26 % >  2 %
        self.assertEqual(within["status"], "MATCHED")
        self.assertEqual(above["status"], "ON_HOLD")
        self.assertIn("differs from PO price", above["match_result"]["lines"][0]["issues"][0])

    def test_quantity_above_received_or_already_invoiced(self):
        po = self.received_po()
        self.assertEqual(self.invoice(po, [(11, "310.00")])["status"], "ON_HOLD")   # more than received
        self.assertEqual(self.invoice(po, [(10, "310.00")])["status"], "MATCHED")
        self.assertEqual(self.invoice(po, [(1, "310.00")])["status"], "ON_HOLD")    # would bill 11 in total

    def test_rematch_after_later_goods_receipt(self):
        po = self.make_po([("PEN-BL-50", 10)])
        po = self.grn(po, [(4, 0)])["purchase_order"]
        inv = self.invoice(po, [(10, "310.00")])
        self.assertEqual(inv["status"], "ON_HOLD")
        self.grn(po, [(6, 0)])
        self.assertEqual(self.call("POST", f"/api/invoices/{inv['id']}/match", "finance")["status"], "MATCHED")

    def test_invoice_validation(self):
        po = self.received_po(2)
        self.invoice(po, [(2, "310.00")], number="DUP-1")
        self.invoice(po, [(2, "310.00")], number="DUP-1", expect=400)               # duplicate number
        self.invoice(po, [(2, "310.123")], expect=422)                              # 3 decimals
        other = self.received_po(1)
        self.call("POST", "/api/invoices", "finance", expect=400, json={
            "po_id": po["id"], "supplier_invoice_no": "X-LINE", "invoice_date": "2026-01-01",
            "lines": [{"po_line_id": other["lines"][0]["id"], "quantity": 1, "unit_price": "310.00"}]})


class PaymentTests(ApiTestCase):
    def test_only_matched_invoices_can_be_paid_once(self):
        po = self.grn(self.make_po([("PEN-BL-50", 4)]), [(4, 0)])["purchase_order"]
        held = self.invoice(po, [(4, "400.00")])
        self.call("POST", f"/api/invoices/{held['id']}/pay", "finance", expect=400)

        po2 = self.grn(self.make_po([("PEN-BL-50", 4)]), [(4, 0)])["purchase_order"]
        inv = self.invoice(po2, [(4, "310.00")])
        key = str(uuid.uuid4())
        first = self.call("POST", f"/api/invoices/{inv['id']}/pay", "finance", key=key)
        again = self.call("POST", f"/api/invoices/{inv['id']}/pay", "finance", key=key)     # retry, same key
        self.assertEqual(first, again)
        self.assertTrue(first["reference"].startswith("SANDBOX-"))
        self.assertEqual(first["amount"], inv["total"])
        self.call("POST", f"/api/invoices/{inv['id']}/pay", "finance", expect=400)          # new key: refused
        paid = self.call("GET", f"/api/invoices/{inv['id']}", "finance")
        self.assertEqual((paid["status"], paid["payment"]["reference"]), ("PAID", first["reference"]))
        self.assertIn("PAYMENT_RELEASED", self.audit_actions())

    def test_invoice_idempotency(self):
        po = self.grn(self.make_po([("PEN-BL-50", 1)]), [(1, 0)])["purchase_order"]
        key = str(uuid.uuid4())
        a = self.invoice(po, [(1, "310.00")], number="IDEM-1", key=key)
        b = self.invoice(po, [(1, "310.00")], number="IDEM-1", key=key)
        self.assertEqual(a["id"], b["id"])
