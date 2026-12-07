-- ProcureHub SQLite schema.
-- Money is stored as TEXT and handled with Python Decimal (never float).
-- Every tenant-owned table carries company_id; every query filters on it.

PRAGMA foreign_keys = ON;

-- ---------- Tenancy & access ----------
CREATE TABLE IF NOT EXISTS companies (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    gstin               TEXT NOT NULL UNIQUE,
    pan                 TEXT NOT NULL,
    match_tolerance_pct TEXT NOT NULL DEFAULT '2.00',   -- three-way match price tolerance
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    company_id    INTEGER NOT NULL REFERENCES companies(id),
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('buyer','approver','finance','procurement_manager','admin')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL
);

-- ---------- Catalogue ----------
CREATE TABLE IF NOT EXISTS suppliers (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL,
    gstin TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id             INTEGER PRIMARY KEY,
    supplier_id    INTEGER NOT NULL REFERENCES suppliers(id),
    sku            TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL,                 -- IT, Office Supplies, Facilities
    specs          TEXT NOT NULL DEFAULT '{}',    -- JSON object
    gst_rate       TEXT NOT NULL,                 -- percent, e.g. '18'
    stock_qty      INTEGER NOT NULL DEFAULT 0,    -- supplier stock
    lead_time_days INTEGER NOT NULL DEFAULT 7
);

-- Company-specific contract prices. min_qty = 1 is the base price,
-- higher min_qty rows are volume tiers.
CREATE TABLE IF NOT EXISTS price_tiers (
    id         INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    min_qty    INTEGER NOT NULL CHECK (min_qty >= 1),
    unit_price TEXT NOT NULL,
    UNIQUE (company_id, product_id, min_qty)
);

-- Company's own stock of a product (used by the Reorder agent).
CREATE TABLE IF NOT EXISTS inventory (
    company_id    INTEGER NOT NULL REFERENCES companies(id),
    product_id    INTEGER NOT NULL REFERENCES products(id),
    on_hand       INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 0,
    reorder_qty   INTEGER NOT NULL DEFAULT 0,
    cost_center   TEXT NOT NULL,
    PRIMARY KEY (company_id, product_id)
);

-- ---------- Budgets & approval matrix ----------
CREATE TABLE IF NOT EXISTS budgets (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    cost_center TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    amount      TEXT NOT NULL,
    committed   TEXT NOT NULL DEFAULT '0.00',
    UNIQUE (company_id, cost_center, fiscal_year)
);

-- A level applies when requisition total >= min_amount.
CREATE TABLE IF NOT EXISTS approval_matrix (
    id         INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    level      INTEGER NOT NULL,
    role       TEXT NOT NULL,
    min_amount TEXT NOT NULL,
    UNIQUE (company_id, level)
);

-- ---------- Cart & requisitions ----------
CREATE TABLE IF NOT EXISTS cart_items (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS requisitions (
    id                INTEGER PRIMARY KEY,
    company_id        INTEGER NOT NULL REFERENCES companies(id),
    number            TEXT NOT NULL UNIQUE,
    buyer_id          INTEGER NOT NULL REFERENCES users(id),
    cost_center       TEXT NOT NULL,
    delivery_location TEXT NOT NULL,
    required_date     TEXT NOT NULL,
    justification     TEXT NOT NULL,
    subtotal          TEXT NOT NULL,
    gst_total         TEXT NOT NULL,
    total             TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('PENDING_APPROVAL','APPROVED','REJECTED','BLOCKED')),
    current_level     INTEGER,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS requisition_lines (
    id             INTEGER PRIMARY KEY,
    requisition_id INTEGER NOT NULL REFERENCES requisitions(id),
    product_id     INTEGER NOT NULL REFERENCES products(id),
    quantity       INTEGER NOT NULL,
    unit_price     TEXT NOT NULL,
    gst_rate       TEXT NOT NULL,
    line_subtotal  TEXT NOT NULL,
    line_gst       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id             INTEGER PRIMARY KEY,
    requisition_id INTEGER NOT NULL REFERENCES requisitions(id),
    level          INTEGER NOT NULL,
    role           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED')),
    decided_by     INTEGER REFERENCES users(id),
    comment        TEXT,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at     TEXT
);

-- ---------- Purchase orders & goods receipt ----------
CREATE TABLE IF NOT EXISTS purchase_orders (
    id             INTEGER PRIMARY KEY,
    company_id     INTEGER NOT NULL REFERENCES companies(id),
    requisition_id INTEGER NOT NULL REFERENCES requisitions(id),
    supplier_id    INTEGER NOT NULL REFERENCES suppliers(id),
    number         TEXT NOT NULL UNIQUE,
    status         TEXT NOT NULL CHECK (status IN ('ISSUED','PARTIALLY_RECEIVED','RECEIVED')),
    expected_date  TEXT NOT NULL,
    total          TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (requisition_id, supplier_id)
);

CREATE TABLE IF NOT EXISTS po_lines (
    id         INTEGER PRIMARY KEY,
    po_id      INTEGER NOT NULL REFERENCES purchase_orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity   INTEGER NOT NULL,
    unit_price TEXT NOT NULL,
    gst_rate   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS grns (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    po_id       INTEGER NOT NULL REFERENCES purchase_orders(id),
    number      TEXT NOT NULL UNIQUE,
    received_by INTEGER NOT NULL REFERENCES users(id),
    notes       TEXT,
    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS grn_lines (
    id           INTEGER PRIMARY KEY,
    grn_id       INTEGER NOT NULL REFERENCES grns(id),
    po_line_id   INTEGER NOT NULL REFERENCES po_lines(id),
    received_qty INTEGER NOT NULL CHECK (received_qty >= 0),
    damaged_qty  INTEGER NOT NULL CHECK (damaged_qty >= 0)
);

-- ---------- Invoices & payments ----------
CREATE TABLE IF NOT EXISTS invoices (
    id                  INTEGER PRIMARY KEY,
    company_id          INTEGER NOT NULL REFERENCES companies(id),
    po_id               INTEGER NOT NULL REFERENCES purchase_orders(id),
    supplier_invoice_no TEXT NOT NULL,
    invoice_date        TEXT NOT NULL,
    subtotal            TEXT NOT NULL,
    gst_total           TEXT NOT NULL,
    total               TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('MATCHED','ON_HOLD','PAID')),
    match_result        TEXT NOT NULL DEFAULT '{}',     -- JSON
    created_by          INTEGER NOT NULL REFERENCES users(id),
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (company_id, po_id, supplier_invoice_no)
);

CREATE TABLE IF NOT EXISTS invoice_lines (
    id         INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    po_line_id INTEGER NOT NULL REFERENCES po_lines(id),
    quantity   INTEGER NOT NULL,
    unit_price TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    invoice_id INTEGER NOT NULL UNIQUE REFERENCES invoices(id),   -- one payment per invoice
    amount     TEXT NOT NULL,
    reference  TEXT NOT NULL,
    status     TEXT NOT NULL,
    paid_by    INTEGER NOT NULL REFERENCES users(id),
    paid_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------- Cross-cutting ----------
CREATE TABLE IF NOT EXISTS idempotency_keys (
    company_id INTEGER NOT NULL,
    key        TEXT NOT NULL,
    endpoint   TEXT NOT NULL,
    response   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, key, endpoint)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY,
    company_id INTEGER,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('USER','AGENT','SYSTEM')),
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    entity     TEXT,
    entity_id  TEXT,
    details    TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    role       TEXT NOT NULL,          -- target role
    message    TEXT NOT NULL,
    source     TEXT NOT NULL,          -- e.g. 'agent:approval'
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ---------- AI-B: RAG documents ----------
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    title       TEXT NOT NULL,
    version     INTEGER NOT NULL,
    filename    TEXT NOT NULL,         -- path relative to DOCS_DIR
    status      TEXT NOT NULL CHECK (status IN ('DRAFT','APPROVED','ARCHIVED')),
    uploaded_by INTEGER REFERENCES users(id),
    approved_by INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (company_id, title, version)
);

CREATE TABLE IF NOT EXISTS doc_chunks (
    id          INTEGER PRIMARY KEY,   -- also the FAISS vector id
    document_id INTEGER NOT NULL REFERENCES documents(id),
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    chunk_index INTEGER NOT NULL,
    text        TEXT NOT NULL,
    embedding   BLOB NOT NULL          -- float32 vector (NumPy bytes)
);

-- ---------- AI-C: agent proposals (human approval queue) ----------
CREATE TABLE IF NOT EXISTS agent_proposals (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    agent       TEXT NOT NULL,
    tool        TEXT NOT NULL,
    args        TEXT NOT NULL,         -- JSON, already validated
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('PENDING','EXECUTED','REJECTED','FAILED')),
    result      TEXT,
    decided_by  INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at  TEXT
);

-- ---------- AI analytics: one row per LLM call, embedding batch or guardrail block ----------
CREATE TABLE IF NOT EXISTS ai_usage (
    id                INTEGER PRIMARY KEY,
    company_id        INTEGER REFERENCES companies(id),
    module            TEXT NOT NULL,          -- buying | rag | agents
    operation         TEXT NOT NULL,          -- extract, explain, answer, route, plan, embed_query, embed_document, screen
    kind              TEXT NOT NULL CHECK (kind IN ('llm','embedding','guardrail')),
    model             TEXT,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    items             INTEGER NOT NULL DEFAULT 0,     -- texts embedded
    latency_ms        INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL CHECK (status IN ('ok','error','invalid_output','blocked')),
    error             TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_company_time ON ai_usage (company_id, created_at);
