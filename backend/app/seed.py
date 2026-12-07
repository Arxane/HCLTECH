"""Demo data. Run from backend/:

    python -m app.seed --reset                  clean start (recommended for demos)
    python -m app.seed --reset --with-samples   also pre-fill in-flight transactions

Clean start: two companies (to show tenant isolation), users for every role,
suppliers, products, contract prices, budgets, inventory and the RAG documents.
No requisitions, POs, invoices, notifications or AI usage: the demo creates them.

--with-samples adds a requisition stuck in approval for 3 days, an overdue,
partly received PO and an invoice on hold, so every agent finds work at once.
Every demo password is: Password@123
"""
import json
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

from .config import settings
from .db import connect, init_db, transaction
from .security import CurrentUser, hash_password
from .services import approval, budget, matching, orders, requisitions

PASSWORD = "Password@123"
SEED_DOCS = Path(__file__).resolve().parents[1] / "seed_docs"

SUPPLIERS = [("TechNova Distributors", "27AAECT1111A1Z1"), ("OfficeMart Supplies", "27AABCO2222B1Z2"),
             ("FacilityPro Solutions", "27AABCF3333C1Z3")]

# sku, supplier_idx, name, category, specs, gst, stock, lead_days
PRODUCTS = [
    ("LAP-DL-5440", 0, "Dell Latitude 5440 Laptop", "IT", {"cpu": "Intel i5", "ram": "16GB", "storage": "512GB SSD", "screen": "14 inch"}, "18", 120, 5),
    ("LAP-HP-840", 0, "HP EliteBook 840 G10 Laptop", "IT", {"cpu": "Intel i7", "ram": "32GB", "storage": "1TB SSD", "screen": "14 inch"}, "18", 40, 7),
    ("LAP-LN-E14", 0, "Lenovo ThinkPad E14 Laptop", "IT", {"cpu": "AMD Ryzen 5", "ram": "8GB", "storage": "256GB SSD", "screen": "14 inch"}, "18", 200, 4),
    ("MON-DL-24", 0, "Dell 24 inch Monitor P2423", "IT", {"size": "24 inch", "resolution": "1920x1200", "ports": "HDMI, DP"}, "18", 300, 3),
    ("KBD-LG-MK", 0, "Logitech MK295 Wireless Keyboard & Mouse", "IT", {"type": "wireless combo"}, "18", 500, 2),
    ("PAP-A4-500", 1, "A4 Copier Paper 75gsm (ream of 500)", "Office Supplies", {"size": "A4", "gsm": "75"}, "12", 5000, 2),
    ("PEN-BL-50", 1, "Blue Ball Pens (box of 50)", "Office Supplies", {"colour": "blue"}, "18", 1000, 2),
    ("TON-HP-26A", 1, "HP 26A Toner Cartridge", "Office Supplies", {"printer": "HP LaserJet Pro M402"}, "18", 80, 3),
    ("CHR-ERG-01", 2, "Ergonomic Office Chair with Lumbar Support", "Facilities", {"material": "mesh", "adjustable": "yes"}, "18", 60, 10),
    ("WTR-DSP-HC", 2, "Hot & Cold Water Dispenser", "Facilities", {"capacity": "20L"}, "18", 15, 8),
]

# company -> sku -> [(min_qty, price)]
PRICES = {
    "meridian": {
        "LAP-DL-5440": [(1, "68500.00"), (10, "66000.00"), (50, "63500.00")],
        "LAP-HP-840": [(1, "112000.00"), (10, "108500.00")],
        "LAP-LN-E14": [(1, "48900.00"), (20, "46500.00")],
        "MON-DL-24": [(1, "16200.00"), (10, "15400.00")],
        "KBD-LG-MK": [(1, "1650.00"), (25, "1520.00")],
        "PAP-A4-500": [(1, "265.00"), (100, "242.00")],
        "PEN-BL-50": [(1, "310.00")],
        "TON-HP-26A": [(1, "5400.00"), (10, "5150.00")],
        "CHR-ERG-01": [(1, "14500.00"), (10, "13600.00")],
        "WTR-DSP-HC": [(1, "11800.00")],
    },
    "northwind": {                     # different, confidential prices for another tenant
        "LAP-DL-5440": [(1, "66900.00")],
        "MON-DL-24": [(1, "15900.00")],
        "PAP-A4-500": [(1, "255.00")],
    },
}

COMPANIES = {
    "meridian": ("Meridian Industries Private Limited", "27AABCM1234A1Z5", "AABCM1234A"),
    "northwind": ("Northwind Traders Private Limited", "29AACCN5678B1Z2", "AACCN5678B"),
}

USERS = {
    "meridian": [("Asha Admin", "admin@meridian.example", "admin"),
                 ("Bala Buyer", "buyer@meridian.example", "buyer"),
                 ("Chitra Approver", "approver@meridian.example", "approver"),
                 ("Farhan Finance", "finance@meridian.example", "finance"),
                 ("Priya Procurement", "pm@meridian.example", "procurement_manager")],
    "northwind": [("Nina Admin", "admin@northwind.example", "admin"),
                  ("Noel Buyer", "buyer@northwind.example", "buyer")],
}

BUDGETS = {"meridian": [("IT-OPS", "2500000.00"), ("ADMIN", "200000.00"), ("FACILITIES", "300000.00")],
           "northwind": [("IT", "500000.00")]}

DOCS = {"meridian": [("Procurement Policy", "meridian_procurement_policy.md")],
        "northwind": [("Confidential Supplier Terms", "northwind_confidential_terms.md")]}


def _user(conn, email) -> CurrentUser:
    r = conn.execute("SELECT id, company_id, name, email, role FROM users WHERE email=?", (email,)).fetchone()
    return CurrentUser(**dict(r))


def seed_master_data(conn) -> dict:
    ids = {}
    with transaction(conn):
        sup_ids = [conn.execute("INSERT INTO suppliers (name, gstin) VALUES (?,?)", s).lastrowid for s in SUPPLIERS]
        prod_ids = {}
        for sku, si, name, cat, specs, gst, stock, lead in PRODUCTS:
            prod_ids[sku] = conn.execute(
                "INSERT INTO products (supplier_id, sku, name, category, specs, gst_rate, stock_qty, lead_time_days) "
                "VALUES (?,?,?,?,?,?,?,?)", (sup_ids[si], sku, name, cat, json.dumps(specs), gst, stock, lead)).lastrowid
        for key, (name, gstin, pan) in COMPANIES.items():
            cid = conn.execute("INSERT INTO companies (name, gstin, pan) VALUES (?,?,?)", (name, gstin, pan)).lastrowid
            ids[key] = cid
            for uname, email, role in USERS[key]:
                conn.execute("INSERT INTO users (company_id, name, email, password_hash, role) VALUES (?,?,?,?,?)",
                             (cid, uname, email, hash_password(PASSWORD), role))
            for sku, tiers in PRICES[key].items():
                for mq, price in tiers:
                    conn.execute("INSERT INTO price_tiers (company_id, product_id, min_qty, unit_price) "
                                 "VALUES (?,?,?,?)", (cid, prod_ids[sku], mq, price))
            for cc, amount in BUDGETS[key]:
                budget.upsert(conn, cid, cc, amount)
            approval.set_matrix(conn, cid, approval.DEFAULT_MATRIX)
        # Meridian inventory: paper and toner are below reorder level -> Reorder agent
        for sku, on_hand, level, qty, cc in [("PAP-A4-500", 12, 40, 150, "ADMIN"), ("TON-HP-26A", 2, 5, 10, "ADMIN"),
                                             ("PEN-BL-50", 30, 10, 20, "ADMIN")]:
            conn.execute("INSERT INTO inventory (company_id, product_id, on_hand, reorder_level, reorder_qty, "
                         "cost_center) VALUES (?,?,?,?,?,?)", (ids["meridian"], prod_ids[sku], on_hand, level, qty, cc))
    ids["products"] = prod_ids
    return ids


def seed_transactions(conn, ids: dict) -> None:
    m, p = ids["meridian"], ids["products"]
    buyer, appr = _user(conn, "buyer@meridian.example"), _user(conn, "approver@meridian.example")
    pm, fin = _user(conn, "pm@meridian.example"), _user(conn, "finance@meridian.example")
    header = {"delivery_location": "Pune HQ, 3rd floor", "required_date": date.today() + timedelta(days=14)}

    # 1) Requisition stuck in approval for 3 days -> Approval agent
    with transaction(conn):
        r1 = requisitions.create(conn, m, buyer.id, {**header, "cost_center": "IT-OPS",
                                 "justification": "Laptops for new developers joining next month"},
                                 [(p["LAP-DL-5440"], 4)])
        conn.execute("UPDATE requisitions SET created_at=datetime('now','-3 days') WHERE id=?", (r1,))

    # 2) Fully approved requisition -> PO (overdue, partially received) -> invoice on hold
    with transaction(conn):
        r2 = requisitions.create(conn, m, buyer.id, {**header, "cost_center": "IT-OPS",
                                 "justification": "Monitors and keyboards for the new support team"},
                                 [(p["MON-DL-24"], 10), (p["KBD-LG-MK"], 10)])
    with transaction(conn):
        approval.decide(conn, appr, r2, "APPROVE", "OK")
    with transaction(conn):
        approval.decide(conn, pm, r2, "APPROVE", "Within contract")
    po = conn.execute("SELECT id FROM purchase_orders WHERE requisition_id=?", (r2,)).fetchone()[0]
    with transaction(conn):
        conn.execute("UPDATE purchase_orders SET expected_date=? WHERE id=?",
                     ((date.today() - timedelta(days=4)).isoformat(), po))
        lines = orders.get_po(conn, m, po)["lines"]
        orders.record_grn(conn, buyer, po, [{"po_line_id": lines[0]["id"], "received_qty": 10, "damaged_qty": 2},
                                            {"po_line_id": lines[1]["id"], "received_qty": 6, "damaged_qty": 0}],
                          "Two monitors arrived with cracked screens")
    with transaction(conn):
        matching.create_invoice(conn, fin, {"po_id": po, "supplier_invoice_no": "TN-INV-7781",
                                            "invoice_date": date.today(),
                                            "lines": [{"po_line_id": lines[0]["id"], "quantity": 10, "unit_price": "15400.00"},
                                                      {"po_line_id": lines[1]["id"], "quantity": 10, "unit_price": "1650.00"}]})


def seed_documents(conn, ids: dict) -> None:
    from .ai.rag import documents
    for key, docs in DOCS.items():
        cid = ids[key]
        for title, fname in docs:
            rel = f"{cid}/{documents.title_slug(title)}_v1_{fname}"
            (settings.DOCS_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SEED_DOCS / fname, settings.DOCS_DIR / rel)
            with transaction(conn):
                doc_id = conn.execute("INSERT INTO documents (company_id, title, version, filename, status) "
                                      "VALUES (?,?,1,?,'DRAFT')", (cid, title, rel)).lastrowid
            doc = dict(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
            try:
                print("  indexed", title, documents.index_document(conn, doc, approver_id=None))
            except Exception as e:      # embedding model / faiss not available
                print(f"  could not index '{title}' ({e}); approve it later from the Knowledge page")


def _drop_all_tables() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                             "AND name NOT LIKE 'sqlite_%'").fetchall()]
        for name in tables:
            conn.execute(f'DROP TABLE IF EXISTS "{name}"')
        conn.execute("VACUUM")
    finally:
        conn.close()


def main() -> None:
    if settings.DB_PATH.exists():
        if "--reset" not in sys.argv:
            sys.exit(f"{settings.DB_PATH} already exists. Run with --reset to recreate it.")
        _drop_all_tables()          # works even while the server holds the file open (Windows)
        shutil.rmtree(settings.DOCS_DIR, ignore_errors=True)
        shutil.rmtree(settings.FAISS_DIR, ignore_errors=True)
        settings.DOCS_DIR.mkdir(parents=True)
        settings.FAISS_DIR.mkdir(parents=True)
    init_db()
    conn = connect()
    ids = seed_master_data(conn)
    print("Seeded companies, users, catalogue, contract prices, budgets and inventory.")
    if "--with-samples" in sys.argv:
        seed_transactions(conn, ids)
        print("Added sample transactions (stuck requisition, overdue PO, invoice on hold).")
    seed_documents(conn, ids)
    conn.close()
    print(f"Done. Log in with e.g. buyer@meridian.example / {PASSWORD}")


if __name__ == "__main__":
    main()
