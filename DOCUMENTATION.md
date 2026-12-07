# ProcureHub — Codebase Documentation

This document explains how ProcureHub is built: the architecture, where each technology is
used and how, the data model, the business workflows, the three AI modules, the security
controls, the API, configuration and how to test it.

---

## Contents

1. [Architecture](#1-architecture)
2. [Folder structure](#2-folder-structure)
3. [Technology map — where each technology lives and how it is used](#3-technology-map)
4. [Setup and running](#4-setup-and-running)
5. [Configuration (environment variables)](#5-configuration)
6. [Data model](#6-data-model)
7. [Core procurement workflow](#7-core-procurement-workflow)
8. [AI-A — Smart Buying Assistant](#8-ai-a--smart-buying-assistant)
9. [AI-B — RAG Knowledge Assistant](#9-ai-b--rag-knowledge-assistant)
10. [AI-C — Procurement Operations Agents](#10-ai-c--procurement-operations-agents)
11. [Security and reliability controls](#11-security-and-reliability-controls)
12. [Frontend](#12-frontend)
13. [API reference](#13-api-reference)
14. [Demo data and a guided demo](#14-demo-data-and-a-guided-demo)
15. [Extending the system](#15-extending-the-system)

---

## 1. Architecture

```text
┌──────────────────────┐   ┌──────────────────────┐   ┌───────────────────────────────────────────┐
│ Frontend (browser)   │   │ Authentication /     │   │ BUSINESS SERVICES LAYER (backend/app)     │
│ HTML5 · CSS3 ·       │──▶│ role checks          │──▶│ routers/ (REST)  →  services/ (rules)     │
│ vanilla JS · Fetch   │   │ security.py          │   │ users, catalogue, pricing, cart,          │
│ Chart.js             │   │ (bearer session +    │   │ requisitions, approvals, POs, GRN,        │
│ Buyer / Approver /   │   │  require_roles)      │   │ invoices, three-way match, payments       │
│ Finance / PM / Admin │   └──────────────────────┘   │            ▲  AI calls only these          │
└──────────────────────┘                              │            │  authorised services          │
                                                      │ ai/  buying_assistant (AI-A)               │
                                                      │      rag/ (AI-B)  agents/ (AI-C)           │
                                                      │      guardrails.py  llm.py                 │
                                                      └───────────────┬───────────────────────────┘
                                                                      │ data access / infra
            ┌─────────────────────────────┬───────────────────────────┼─────────────────────────────┐
            ▼                             ▼                           ▼                             ▼
   SQLite (sqlite3)              FAISS index per company     Local file store             LLM (Ollama, OpenAI-
   users, products, prices,      data/faiss/*.index          data/documents/<company>/    compatible API via HTTPX)
   budgets, requisitions, POs,   (document embeddings,       approved PDF / Markdown      extraction, explanations,
   GRNs, invoices, payments,     similarity search)          knowledge base               grounded answers,
   audit log, doc metadata                                                                 tool selection
```

The design follows three rules:

1. **Routers are thin.** `routers/*.py` parse and validate input (Pydantic), check the role,
   open a transaction and call a service. All business rules live in `services/*.py`.
2. **AI never bypasses business services.** The AI modules call the same service functions as
   the human UI, for example `requisitions.create` and `matching.three_way_match`. So budget
   checks, the approval matrix and tenant checks always apply. The LLM never computes money and
   never writes to the database directly.
3. **AI is optional.** If the LLM, the embedding model or FAISS is unavailable, the AI
   endpoints return HTTP 503 or fall back to rules or templates. The manual procurement
   workflow keeps working. See the `LLMUnavailable` handler in `main.py`.

---

## 2. Folder structure

```text
HCLTECH/
├── README.md                      quick start
├── DOCUMENTATION.md               this file
├── .gitignore                     ignores .venv/, data/, __pycache__/
├── data/                          created at runtime (git-ignored)
│   ├── procurehub.db              SQLite database
│   ├── documents/<company_id>/    uploaded PDF / Markdown files
│   └── faiss/company_<id>.index   one FAISS index per company
├── backend/
│   ├── requirements.txt
│   ├── seed_docs/                 demo policy documents for the RAG assistant
│   └── app/
│       ├── main.py                FastAPI app, routers, error handlers, static frontend, scheduler start
│       ├── config.py              settings from environment variables (LLM, RAG, agents, paths)
│       ├── schema.sql             all CREATE TABLE statements
│       ├── db.py                  sqlite3 connection, init, transaction(), fetch helpers, doc numbering
│       ├── security.py            password hashing, session tokens, get_current_user, require_roles
│       ├── models.py              Pydantic request models (input validation, GSTIN/PAN rules)
│       ├── money.py               Decimal helpers (rounding to paise)
│       ├── errors.py              BusinessError / NotFound / Forbidden / Conflict
│       ├── audit.py               audit-log writer
│       ├── idempotency.py         Idempotency-Key storage and replay
│       ├── seed.py                demo data (python -m app.seed --reset)
│       ├── services/              business logic
│       │   ├── pricing.py         contract catalogue, volume tiers, GST, cart totals
│       │   ├── budget.py          fiscal year, budget check, atomic commit
│       │   ├── requisitions.py    create requisition (price → budget → approval chain)
│       │   ├── approval.py        approval matrix, decisions, final approval → PO
│       │   ├── orders.py          PO generation, GRN, backorders
│       │   └── matching.py        invoices, three-way matching, sandbox payment
│       ├── routers/               REST endpoints (FastAPI APIRouter)
│       │   ├── auth.py            register company, login/logout, users
│       │   ├── catalogue.py       catalogue, contract prices, cart
│       │   ├── requisitions.py    requisitions, approvals
│       │   ├── orders.py          purchase orders, GRN
│       │   ├── invoices.py        invoices, re-match, pay
│       │   ├── admin.py           budgets, approval matrix, inventory, audit, notifications
│       │   ├── ai_buying.py       AI-A endpoint
│       │   ├── ai_rag.py          AI-B endpoints
│       │   └── ai_agents.py       AI-C endpoints
│       └── ai/
│           ├── llm.py             HTTPX client for OpenAI-compatible /chat/completions (Ollama by default)
│           ├── guardrails.py      prompt-injection screen, untrusted-data wrapping
│           ├── buying_assistant.py  AI-A
│           ├── rag/               AI-B
│           │   ├── ingest.py      pypdf text extraction, chunking
│           │   ├── embeddings.py  Sentence Transformers (all-MiniLM-L6-v2) + NumPy normalisation
│           │   ├── store.py       FAISS index build / search per company
│           │   ├── documents.py   upload, version, approve, index
│           │   └── answer.py      retrieval + grounded answer + citations + confidence
│           └── agents/            AI-C
│               ├── tools.py       tool registry (Pydantic args, sensitive flag)
│               ├── agents.py      Approval, Reorder, Invoice, Delivery agents
│               ├── orchestrator.py  routing, LLM function calling, guardrails, HITL, audit
│               └── scheduler.py   optional APScheduler periodic run
└── frontend/
    ├── index.html                 login, registration, app shell
    ├── css/style.css              all styling (responsive grid / flexbox)
    └── js/
        ├── api.js                 Fetch wrapper (token, JSON, Idempotency-Key, errors)
        ├── ui.js                  HTML escaping, tables, toasts, money formatting
        ├── main.js                role-based navigation, hash router, auth forms
        └── views/                 one module per page (catalogue, cart, requisitions, approvals,
                                   orders, invoices, budgets, assistant, knowledge, agents, admin, audit, home)
```

---

## 3. Technology map

### 3.1 Frontend

| Technology | Where | How it is used |
| --- | --- | --- |
| HTML5 | `frontend/index.html` | Login and registration forms plus the app shell (`<nav>`, `<main id="view">`). Pages are rendered into `<main>` by the view modules. Native form validation (`required`, `type="email"`, `min`, `maxlength`). |
| CSS3 | `frontend/css/style.css` | CSS variables for colours, CSS Grid for the layout and `.grid` forms, Flexbox for `.row`, and a `@media (max-width: 760px)` rule that stacks the navigation on small screens. Status badges are coloured by CSS class (`.badge.APPROVED`, `.badge.ON_HOLD`, …). |
| Vanilla JavaScript | `frontend/js/**` | ES modules (`<script type="module">`), no framework. `main.js` routes on `location.hash`. Each `views/*.js` exports `render(el, user)`. |
| Fetch API | `frontend/js/api.js` → `api()` | Every call goes through one function. It adds `Authorization: Bearer <token>`, adds `Idempotency-Key` when given, serialises JSON (or `FormData` for uploads), and turns FastAPI/Pydantic error bodies into readable messages. A 401 clears the session. |
| JSON | `api.js`, all routers | Request and response bodies. Money is sent as strings such as `"15400.00"` so that no float rounding happens. |
| Chart.js (optional) | `index.html` (CDN), `views/budgets.js` | Stacked horizontal bar chart of committed and available budget per cost center. The page still works if the CDN cannot be reached (`if (window.Chart)`). |

### 3.2 Backend

| Technology | Where | How it is used |
| --- | --- | --- |
| Python 3.11 | `backend/app/**` | All backend code. |
| FastAPI | `main.py`, `routers/*.py` | `APIRouter` per area. Dependencies `Depends(get_db)` and `Depends(require_roles(...))` inject the DB connection and the authorised user. Exception handlers map `BusinessError` → 4xx and `LLMUnavailable` → 503. Interactive docs at `/docs`. |
| Uvicorn | run command | ASGI server: `uvicorn app.main:app --reload`. |
| Pydantic v2 | `models.py`, `ai/buying_assistant.py`, `ai/rag/answer.py`, `ai/agents/tools.py`, `ai/agents/orchestrator.py` | (1) Validates every request body: GSTIN/PAN format and consistency, positive quantities, `damaged ≤ received`, at most 2 decimal places for money, no past delivery dates. (2) Validates LLM JSON output (`ExtractedRequirements`, `RagAnswer`, `Explanation`, `Routing`). (3) Validates agent tool arguments, and its `model_json_schema()` produces the function-calling schema sent to the LLM. |
| Starlette | used through FastAPI | `StaticFiles` serves `frontend/` at `/`. `JSONResponse` is used in the exception handlers. The lifespan handler initialises the DB and the scheduler. |
| REST APIs | `routers/*.py` | Resource-style endpoints under `/api/...` (see §13). |
| HTTPX | `ai/llm.py` | `httpx.post(f"{LLM_BASE_URL}/chat/completions", ...)` with a timeout. Network, HTTP and parse errors become `LLMUnavailable`. |
| Python `Decimal` | `money.py`, `services/pricing.py`, `budget.py`, `matching.py`, `orders.py` | All money arithmetic: tier price × qty, GST, totals, budget available/committed, price-difference %. Rounded with `ROUND_HALF_UP` to 0.01 and stored as TEXT. Floats are never used for money. |

### 3.3 Database and storage

| Technology | Where | How it is used |
| --- | --- | --- |
| SQLite | `data/procurehub.db`, `schema.sql` | Main relational database (§6). WAL journal mode, foreign keys on, 5 s busy timeout. |
| SQL | `schema.sql`, every service | Parameterised queries only (`?` placeholders), so there is no SQL injection. `CHECK` constraints on statuses and roles. `UNIQUE` constraints enforce business rules: one payment per invoice, one PO per supplier per requisition, unique supplier invoice number per PO. |
| `sqlite3` | `db.py` | `connect()` uses `isolation_level=None`, so transactions are explicit. `transaction()` runs `BEGIN IMMEDIATE … COMMIT/ROLLBACK`, which takes the write lock up front so read-check-write sequences (budget commit, payment) are atomic. |
| FAISS (faiss-cpu) | `ai/rag/store.py` | `IndexIDMap(IndexFlatIP(384))`, one file per company. Vector ids are `doc_chunks.id`. `rebuild()` and `search()`. |
| Local file storage | `data/documents/<company_id>/` (`ai/rag/documents.py`) | Uploaded PDF/Markdown files, stored as `<title-slug>_v<version>_<filename>`. |
| NumPy | `ai/rag/embeddings.py`, `store.py` | L2-normalises embeddings, converts vectors to and from SQLite BLOBs (`tobytes` / `frombuffer`) and stacks them for FAISS. |

### 3.4 AI-A — Smart Buying Assistant

| Technology | Where | How it is used |
| --- | --- | --- |
| LLM API | `ai/llm.py`, `ai/buying_assistant.py` | Two calls: `extract()` (requirements) and an explanation call (wording only). |
| OpenAI-compatible API | `ai/llm.py` | `POST /chat/completions` with `messages`, `temperature: 0`, `response_format: {"type": "json_object"}`. Works with Ollama (default), OpenAI, Groq, vLLM and others. |
| HTTPX | `ai/llm.py` | Transport for the calls above. |
| Prompt engineering | `EXTRACT_PROMPT`, `EXPLAIN_PROMPT` | Exact JSON schema in the prompt, explicit rules ("never invent a quantity", "repeat numbers exactly"), and a few-shot example (needed for small local models). User text is wrapped in `<user_input>` tags. |
| Structured JSON output | `chat_json()` | JSON mode, plus `_extract_json()`, which removes code fences or prose that local models sometimes add. |
| Pydantic / JSON Schema | `RequirementItem`, `ExtractedRequirements`, `Explanation` | Validate LLM output. Invalid output raises `LLMUnavailable` instead of reaching business code. |
| SQLite | `pricing.catalogue()` | Only products with a contract price for *this* company are candidates. |
| Python | `search()`, `evaluate()`, `recommend()` | Keyword matching, spec check, tier price, GST, stock, lead time against the required date, max unit price, and budget availability. All numbers in the answer come from here. |

### 3.5 AI-B — RAG Knowledge Assistant

| Technology | Where | How it is used |
| --- | --- | --- |
| pypdf | `ai/rag/ingest.py` → `extract_text()` | `PdfReader(path).pages[i].extract_text()`. |
| Markdown | `backend/seed_docs/*.md`, `ingest.py` | Policy documents are stored as Markdown and read as UTF-8 text. Headings and paragraphs give natural chunk boundaries. |
| pathlib | `ingest.py`, `documents.py`, `config.py` | File paths, suffix checks (`.pdf`, `.md`), directory creation, safe file names. |
| python-multipart | `routers/ai_rag.py` | `UploadFile = File(...)` and `title: str = Form(...)` for document upload. |
| Sentence Transformers | `ai/rag/embeddings.py` | `SentenceTransformer(EMBEDDING_MODEL).encode(texts)`, loaded lazily once. |
| all-MiniLM-L6-v2 | `config.EMBEDDING_MODEL` | 384-dimension sentence embeddings. Downloaded from Hugging Face on first use. |
| PyTorch | dependency of Sentence Transformers | Runs the model on CPU (`device="cpu"`). |
| Hugging Face Transformers | dependency of Sentence Transformers | Tokeniser and model weights. |
| FAISS | `ai/rag/store.py` | Exact inner-product search over the company's index. |
| NumPy | `embeddings.py`, `store.py` | Normalisation, so that inner product = cosine similarity. BLOB conversion. |
| Cosine similarity | `store.search()` score, `answer.py` | Score threshold `RAG_MIN_SCORE` (default 0.30) filters weak hits. Confidence high ≥ 0.60, medium ≥ 0.45, otherwise low. |
| SQLite | `documents`, `doc_chunks` tables | Document metadata, version, status (DRAFT/APPROVED/ARCHIVED), chunk text, embedding BLOB and company ownership. Every hit is re-checked against SQLite. |
| LLM API | `answer.ask()` | Generates the answer from the retrieved chunks only. |
| Prompt engineering | `ANSWER_PROMPT` | "Use ONLY the sources", "cite [S1]…", "never use outside knowledge", returns a JSON schema. |

### 3.6 AI-C — Agentic AI

| Technology / technique | Where | How it is used |
| --- | --- | --- |
| LLM API | `orchestrator.plan()`, `orchestrator.route()` | Chooses which tool to call for each observed issue, and routes free-text goals to agents. |
| LLM function calling | `orchestrator.plan()` | Sends `tools=[{"type":"function","function":{name, description, parameters}}]`. Reads `message.tool_calls[*].function.{name, arguments}`. Ollama supports this for models such as qwen2.5 and llama3.1. |
| Python | `agents.py` | Four agents. Each has a read-only `observe()` SQL query, an `allowed_tools` list and a rule-based `fallback()`. |
| Custom Python orchestrator | `orchestrator.py` | `run()` → `route()` → `observe()` → `plan()` → `handle()` for each call. Also `decide()` for human approval. |
| Pydantic | `tools.py` argument models | `ReminderArgs`, `RematchArgs`, `ReorderArgs` validate LLM arguments and generate the JSON schema for function calling. |
| Tool registry | `tools.py` → `REGISTRY`, `@register` | The only actions an agent can take. Payment, approval and deletion tools do not exist. |
| Guardrails | `orchestrator.handle()`, `guardrails.py` | Unknown tool or tool outside the agent's allow-list → rejected and audited. Invalid args → rejected and audited. At most `AGENT_MAX_ACTIONS` per agent per run. Duplicate suppression. Tenant ownership checked inside every tool. Observations are wrapped as untrusted data. |
| Human-in-the-loop | `agent_proposals` table, `orchestrator.decide()`, Agents page | Tools flagged `sensitive=True` (`create_reorder_requisition`) are stored as PENDING proposals. A procurement manager or admin approves or rejects. Arguments are re-validated before execution. |
| SQLite | `agent_proposals`, `notifications`, `audit_log` | Proposals and their state, executed results, reminders, and the full audit trail. |
| APScheduler (optional) | `ai/agents/scheduler.py` | `BackgroundScheduler` runs all agents for all companies every `AGENT_SCHEDULE_MINUTES`. Off when the value is 0 or the package is missing. |

---

## 4. Setup and running

### 4.1 Prerequisites

- Python 3.10 or newer
- [Ollama](https://ollama.com) for the local LLM. Optional: without it, AI features degrade gracefully.

### 4.2 Install

From the repository root:

```bash
python -m venv .venv
# CPU-only PyTorch (much smaller than the CUDA build)
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r backend\requirements.txt
```

On Linux or macOS, use `.venv/bin/python` instead of `.venv\Scripts\python`.

### 4.3 Local LLM with Ollama

```bash
ollama pull qwen2.5:3b      # default model in config.py; small, supports tool calling
ollama serve                # not needed if the Ollama desktop app is running
```

Ollama serves an OpenAI-compatible API at `http://localhost:11434/v1`, which is the default
`LLM_BASE_URL`. No API key is needed. For better quality, use a larger model:

```bash
ollama pull llama3.1:8b
set LLM_MODEL=llama3.1:8b          # PowerShell: $env:LLM_MODEL="llama3.1:8b"
```

To use a hosted OpenAI-compatible service instead, set `LLM_BASE_URL`, `LLM_API_KEY` and
`LLM_MODEL`. To turn the LLM off completely, set `LLM_BASE_URL=` (empty).

### 4.4 Seed and run

```bash
cd backend
..\.venv\Scripts\python -m app.seed --reset     # creates data/procurehub.db and indexes demo docs
..\.venv\Scripts\python -m uvicorn app.main:app --reload
```

- App: <http://localhost:8000>
- API docs (Swagger UI): <http://localhost:8000/docs>

The first seed downloads the `all-MiniLM-L6-v2` embedding model (about 90 MB). If that fails
(no internet, or packages missing), the seed still finishes: the documents stay DRAFT, and you
can approve them later from the Knowledge page.

---

## 5. Configuration

All settings are in `backend/app/config.py` and are read from environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATA_DIR` | `<repo>/data` | Where the DB, documents and FAISS indexes live |
| `DB_PATH` | `$DATA_DIR/procurehub.db` | SQLite file |
| `SESSION_HOURS` | `12` | Login session lifetime |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible base URL (Ollama). Empty = AI off |
| `LLM_API_KEY` | *(empty)* | Bearer key. Not needed for Ollama |
| `LLM_MODEL` | `qwen2.5:3b` | Model name |
| `LLM_TIMEOUT` | `120` | Seconds per LLM call (local CPU inference can be slow) |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Sentence Transformers model |
| `RAG_TOP_K` | `5` | Chunks retrieved per question |
| `RAG_MIN_SCORE` | `0.30` | Minimum cosine similarity for a chunk to count as evidence |
| `AGENT_SCHEDULE_MINUTES` | `0` | > 0 runs all agents periodically (needs `apscheduler`) |
| `AGENT_STALE_APPROVAL_HOURS` | `24` | When the Approval agent considers a requisition stuck |
| `AGENT_MAX_ACTIONS` | `5` | Maximum tool calls per agent per run |

The three-way-match price tolerance is stored per company in `companies.match_tolerance_pct`
(default 2.00 %).

---

## 6. Data model

Tables are defined in `backend/app/schema.sql`. Money columns are `TEXT` and hold Decimal
strings.

| Table | Purpose | Key rules |
| --- | --- | --- |
| `companies` | Tenants | `gstin` UNIQUE. `match_tolerance_pct` |
| `users` | People | `role` ∈ buyer, approver, finance, procurement_manager, admin. `email` UNIQUE |
| `sessions` | Login sessions | Only a SHA-256 of the token is stored, with an expiry |
| `suppliers`, `products` | Shared supplier catalogue | specs JSON, `gst_rate`, supplier `stock_qty`, `lead_time_days` |
| `price_tiers` | **Company-specific** contract prices | `min_qty = 1` is the base price, higher `min_qty` rows are volume tiers. A product is in a company's catalogue only if it has a tier for that company |
| `inventory` | Company stock levels | Used by the Reorder agent. Increased by accepted GRN quantities |
| `budgets` | Cost-center budget per fiscal year | `amount`, `committed`. Available = amount − committed |
| `approval_matrix` | Configurable approval levels | A level applies when total ≥ `min_amount` |
| `cart_items` | Per-user cart | |
| `requisitions`, `requisition_lines` | Requests with snapshot prices | status PENDING_APPROVAL / APPROVED / REJECTED / BLOCKED. `current_level` |
| `approvals` | One row per required level | PENDING / APPROVED / REJECTED, decided_by, comment |
| `purchase_orders`, `po_lines` | One PO per supplier per requisition | ISSUED / PARTIALLY_RECEIVED / RECEIVED. `expected_date` |
| `grns`, `grn_lines` | Goods receipts | `received_qty`, `damaged_qty`. Accepted = received − damaged |
| `invoices`, `invoice_lines` | Supplier invoices | MATCHED / ON_HOLD / PAID. `match_result` JSON |
| `payments` | Sandbox payments | `invoice_id` UNIQUE, so an invoice can be paid only once |
| `idempotency_keys` | Stored responses for retries | PK (company, key, endpoint) |
| `audit_log` | Every state change | actor_type USER / AGENT / SYSTEM, details JSON |
| `notifications` | Reminders created by agents | Targeted at a role |
| `documents`, `doc_chunks` | RAG knowledge base | version per title, DRAFT / APPROVED / ARCHIVED. Chunk text and embedding BLOB |
| `agent_proposals` | Agent actions and the HITL queue | PENDING / EXECUTED / REJECTED / FAILED |

Backorder is not stored. It is computed as `ordered − Σ(received − damaged)` in
`orders.po_lines_with_receipts()`.

---

## 7. Core procurement workflow

```text
Company registration (GSTIN + PAN) → login
   → catalogue search (manual) or AI-A assistant
   → cart: tier price + GST + totals (backend)
   → create requisition ── budget check ──✗──▶ BLOCKED (HTTP 400, audited, nothing saved)
                                 │ ✓
                                 ▼
             approval chain from the approval matrix (level 1..n)
                 any reject ──▶ REJECTED
                 all approve ──▶ final budget re-check + commit + PO generation (one transaction)
   → supplier delivers → buyer records GRN (received, damaged) → backorders tracked
   → finance records supplier invoice → three-way match
         mismatch beyond tolerance ──▶ ON_HOLD (re-match later)
         matched ──▶ sandbox payment (once) ──▶ PAID
```

### 7.1 Registration and users — `routers/auth.py`

- `CompanyRegistration` (`models.py`) checks the PAN format `AAAAA9999A` and the GSTIN format
  (2-digit state code + PAN + entity code + `Z` + checksum character). It also requires
  GSTIN characters 3–12 to equal the PAN.
- Registration creates the company and its first **admin** user, and installs the default
  approval matrix (approver ≥ 0, procurement manager ≥ ₹50,000, finance ≥ ₹5,00,000).
- The admin creates the other users (`POST /api/users`).

### 7.2 Catalogue and pricing — `services/pricing.py`

- `catalogue()` returns only products that have a `price_tiers` row for the caller's company,
  so each organisation sees only its own contract prices.
- `unit_price()` picks the tier with the highest `min_qty ≤ quantity`.
- `price_line()` calculates `subtotal = unit × qty` and `gst = subtotal × rate / 100`, both rounded to
  paise. `price_lines()` sums them. The cart endpoint returns these figures, so the browser
  never calculates money.

### 7.3 Requisition and budget — `services/requisitions.py`, `services/budget.py`

- `requisitions.create()` prices the cart, calls `budget.check()` and raises if
  `total > amount − committed`. The router then audits `REQUISITION_BLOCKED` and returns HTTP 400.
- Otherwise it inserts the requisition, its lines (snapshot prices) and one `approvals` row per
  level returned by `approval.required_levels(total)`.
- Fiscal year is the Indian April–March year (`FY2026-27`), see `budget.fiscal_year()`.

### 7.4 Approvals — `services/approval.py`

- `pending_for(user)` lists requisitions whose *current* level belongs to the user's role.
- `decide()` checks: the requisition is pending, the step's role equals the user's role, and
  the user is **not the requester** (separation of duties).
- After the last level, `finalize()` runs inside the same `BEGIN IMMEDIATE` transaction:
  it re-checks the budget (another requisition may have used it meanwhile). If the budget is
  short, the requisition becomes BLOCKED. Otherwise it is APPROVED and `orders.generate_pos()`
  commits the budget and creates the POs. Either everything commits or nothing does.

### 7.5 Purchase orders, GRN and backorders — `services/orders.py`

- One PO per supplier. `expected_date` = today + the longest lead time among its lines.
- `record_grn()` rejects lines that are not on the PO, `damaged > received`, and accepted
  quantities above the outstanding quantity. It increases company inventory by the accepted
  quantity and sets the PO to PARTIALLY_RECEIVED or RECEIVED.

### 7.6 Three-way matching and payment — `services/matching.py`

For each invoice line, `three_way_match()` compares:

| Check | Source A | Source B | Fails when |
| --- | --- | --- | --- |
| Quantity | invoice qty | GRN accepted qty − qty already invoiced on other invoices | invoice qty is higher |
| Price | invoice unit price | PO unit price | difference % > company tolerance |

Any failure → `ON_HOLD`, with per-line issues stored in `match_result`. Otherwise →
`MATCHED`. `POST /invoices/{id}/match` re-runs the match, for example after a later GRN.
`pay()` accepts only MATCHED invoices and creates a `SANDBOX-XXXXXXXXXXXX` reference (no
real money moves). The UNIQUE `payments.invoice_id` and the Idempotency-Key prevent double
payment.

---

## 8. AI-A — Smart Buying Assistant

File: `backend/app/ai/buying_assistant.py`. Endpoint: `POST /api/ai/buying/recommend`.

```text
buyer text ─▶ guardrails.screen_input ─▶ LLM extract (JSON) ─▶ Pydantic validate
   ─▶ complete? (every item has a quantity)
         no  ─▶ {"status":"NEEDS_CLARIFICATION","question":"How many laptops do you need?"}
         yes ─▶ search company contract catalogue (SQLite)
               ─▶ evaluate each candidate in Python:
                    tier price, GST, line total, supplier stock, delivery date vs required_by,
                    requested specs present?, max unit price
               ─▶ rank: fewest warnings, then cheapest
               ─▶ budget check for the chosen cost center
               ─▶ LLM writes a short explanation of the computed facts (template if LLM is down)
```

Points to note:

- **The LLM never produces numbers we use.** Prices, totals and budget come from
  `pricing.price_line` and `budget.available`. The explanation prompt is told to repeat the
  given numbers only.
- **The completeness rule is enforced in code.** If any item has no quantity, the backend
  asks for that quantity, whatever question the model suggested. A `required_by` date that is
  not in the future is ignored, because small models sometimes invent "today".
- **Only real catalogue products can be recommended.** The LLM returns product *types*, and
  the backend searches the company's own catalogue.
- The frontend (`views/assistant.js`) keeps the conversation and resends all buyer messages
  each turn, so answers to clarifying questions are combined with the original request. Each
  option has an **Add to cart** button that calls the normal cart API.

---

## 9. AI-B — RAG Knowledge Assistant

Files: `backend/app/ai/rag/*`. Endpoints: `/api/ai/rag/documents`, `/api/ai/rag/ask`.

### 9.1 Document ingestion (`documents.py`, `ingest.py`, `embeddings.py`, `store.py`)

```text
upload (PDF/MD, ≤10 MB, PM/admin) ─▶ saved to data/documents/<company>/ ─▶ documents row: DRAFT, version n
approve ─▶ extract text (pypdf / UTF-8) ─▶ chunk (~800 chars, 150 overlap, paragraph-aware)
        ─▶ embed (all-MiniLM-L6-v2, normalised) ─▶ doc_chunks rows (text + BLOB)
        ─▶ older APPROVED versions of the same title → ARCHIVED
        ─▶ rebuild FAISS index for this company from APPROVED chunks only
```

- **Version control:** uploading the same title again creates version n+1 as DRAFT. Only
  when it is approved does it replace the previous version in search.
- **Approved-only:** DRAFT and ARCHIVED documents are never in the index.
- SQLite is the source of truth. The FAISS file is a cache that can always be rebuilt
  (`store.rebuild`).

### 9.2 Question answering (`answer.py`)

```text
question ─▶ guardrails.screen_input ─▶ query embedding ─▶ FAISS search in company_<id>.index (top K)
  ─▶ drop hits with cosine < RAG_MIN_SCORE
  ─▶ re-check each hit in SQLite: same company_id AND document APPROVED
  ─▶ none left ─▶ "No information available…" (confidence: none, follow-up: yes)
  ─▶ LLM gets chunks labelled [S1]..[Sn] inside <document> tags, returns JSON
     {answer, citations, needs_follow_up, follow_up_reason}
  ─▶ keep only citations that were actually retrieved; none valid ─▶ "No information available"
  ─▶ response: answer, sources (title, version, chunk, similarity, excerpt),
               confidence (from similarity of cited chunks), follow-up indicator
```

**Preventing confidential leakage between organisations:**

1. Each company has its own FAISS index file, so a query can only search that company's vectors.
2. Every hit is re-checked in SQL with `company_id = ?` before its text is used.
3. Documents are uploaded and approved under the user's own company only.

With the demo data, a Meridian user asking about "laptop rebates" never sees Northwind's
confidential terms.

**Fallback:** if the LLM is down, the endpoint returns the most relevant passage
(extractive) with its source, marked `ai_generated: false`. If the embedding model or FAISS is
unavailable, it returns HTTP 503.

---

## 10. AI-C — Procurement Operations Agents

Files: `backend/app/ai/agents/*`. Endpoints: `/api/ai/agents/run`, `/api/ai/agents/proposals`.

### 10.1 Agents (`agents.py`)

| Agent | Observes (read-only SQL) | Allowed tools | Rule-based fallback |
| --- | --- | --- | --- |
| Approval | requisitions waiting ≥ `AGENT_STALE_APPROVAL_HOURS` at their current level | `send_reminder` | remind the role that owns the step |
| Reorder | inventory with `on_hand ≤ reorder_level`, and no pending proposal, open requisition or open PO for that product | `create_reorder_requisition` | propose `reorder_qty` on the inventory's cost center |
| Invoice | invoices ON_HOLD (and whether a GRN arrived after the last match) | `rematch_invoice`, `send_reminder` | re-match if there is a new GRN, otherwise alert finance |
| Delivery | POs not fully received past `expected_date`, with backorder qty | `send_reminder` | alert buyers to follow up with the supplier |

### 10.2 Tools (`tools.py`)

| Tool | Sensitive? | Effect |
| --- | --- | --- |
| `send_reminder(role, message, entity, entity_id)` | no | Inserts a notification for a role, after checking that the entity belongs to the company |
| `rematch_invoice(invoice_id)` | no | Re-runs `matching.three_way_match` |
| `create_reorder_requisition(product_id, quantity, cost_center)` | **yes** | Calls `requisitions.create`, the same path as a human request, so pricing, budget block and approval matrix all apply. The human who approved the proposal becomes the requester |

There is **no** tool for paying, approving, deleting or changing prices. An agent cannot do
these things whatever the LLM outputs.

### 10.3 Orchestrator (`orchestrator.py`)

```text
run(goal?) ─▶ screen goal ─▶ route: keywords → LLM routing (validated) → all agents
  for each agent:
    observations = agent.observe()               (nothing found → skip)
    calls = plan(): LLM function calling with only this agent's tools
            (LLM unavailable or no tool calls → agent.fallback(observations))
    for each call (max AGENT_MAX_ACTIONS):
       tool unknown or not allowed for this agent → REJECTED_UNSAFE_TOOL  (audited)
       args fail Pydantic validation             → INVALID_ARGUMENTS     (audited)
       same action pending / done in last 24h    → SKIPPED_DUPLICATE
       tool.sensitive → agent_proposals PENDING  → PENDING_HUMAN_APPROVAL (audited)
       otherwise      → execute in a transaction → EXECUTED / FAILED      (audited)
```

**Human approval** (`decide()`): a procurement manager or admin approves or rejects a
PENDING proposal on the Agents page. On approval the stored arguments are re-validated and the
tool runs with the human as the actor. A business failure, such as an exceeded budget, marks
the proposal FAILED with the reason. Every step is written to `audit_log` with
`actor_type = AGENT` or `USER`.

**Scheduling:** set `AGENT_SCHEDULE_MINUTES=30` (and install `apscheduler`) to run all agents
for all companies every 30 minutes. Duplicate suppression stops repeated runs from spamming
reminders or proposals.

---

## 11. Security and reliability controls

| Requirement | Implementation |
| --- | --- |
| Authentication | `security.py`: PBKDF2-HMAC-SHA256 (200k iterations, random salt) password hashes. Random 256-bit bearer tokens; only their SHA-256 is stored; tokens expire. Deactivated users are rejected. |
| Authorisation | `require_roles(...)` on every mutating endpoint. Approval steps also check the step role and forbid self-approval. Buyers see only their own requisitions. |
| Data isolation (multi-tenancy) | Every tenant table has `company_id`. Every query filters by `user.company_id` (taken from the session, never from the request). Per-company FAISS index plus SQL re-check. Cross-tenant ids return 404. |
| Transactional integrity | `db.transaction()` (`BEGIN IMMEDIATE`) wraps requisition creation, approvals with PO generation and budget commit, GRN, invoice and payment. Any error rolls everything back. |
| Input validation | Pydantic models in `models.py` (formats, ranges, decimal places, dates), plus business checks in services (catalogue membership, PO-line ownership, outstanding quantities). |
| Idempotency | `Idempotency-Key` header on create requisition, create invoice and pay. The first response is stored in `idempotency_keys` in the same transaction and replayed on retry. Database UNIQUE constraints are a second guard. |
| Money accuracy | `Decimal` everywhere, rounding half-up to paise, stored as TEXT. |
| AI output validation | `llm.chat_json()` validates against Pydantic models. RAG citations must be among the retrieved sources. Agent tool names and arguments are checked against the registry and its models. AI-A products come only from the catalogue query. |
| Prompt-injection protection | `guardrails.screen_input()` rejects override phrases ("ignore previous instructions", "reveal your system prompt", role tags, "approve all invoices", …). Untrusted text (user input, documents, DB observations) is wrapped in tags with look-alike tags stripped, and every system prompt states that tagged content is data. Even a successful injection cannot do much: the LLM cannot reach money, payments or approvals. |
| Audit trail | `audit.py` logs company registration, users, prices, budgets, matrix, requisitions (including blocked ones), approvals, PO generation, GRNs, invoices, re-matches, payments, documents and every agent proposal, execution or rejection. |
| AI unavailable | `LLMUnavailable` → HTTP 503 with a clear message. AI-A explanation falls back to a template, AI-B to an extractive answer, AI-C to rule-based planning. Missing faiss or sentence-transformers packages do not stop the app from starting (lazy imports). |
| XSS | The frontend escapes every server value with `ui.esc()` before inserting HTML. |

---

## 12. Frontend

- **Single page, hash-routed** (`main.js`). `ROUTES` maps each page to its label, nav
  group, view module and the roles that may see it. The backend enforces the same roles; the
  frontend only hides links.
- **Views** (`js/views/`):

| View | Roles | What it does |
| --- | --- | --- |
| `home.js` | all | Notifications for your role (from agents) |
| `catalogue.js` | all (buy: buyer, PM) | Search, specs, price tiers, GST, stock, lead time, add to cart |
| `cart.js` | buyer, PM | Backend-priced cart, requisition form with cost-center budget shown |
| `assistant.js` | buyer, PM | AI-A chat, clarifying questions, recommendations, add to cart |
| `requisitions.js` | all | List and detail: lines, approval chain, POs |
| `approvals.js` | approver, finance, PM, admin | Inbox for your role, approve or reject with comment |
| `orders.js` | all (GRN: buyer, PM) | POs, received / damaged / accepted / backorder, GRN entry |
| `invoices.js` | finance, PM, admin | Invoice entry pre-filled from GRN, match result, re-match, pay |
| `budgets.js` | all (edit: admin, finance) | Chart.js committed vs available, budget editing |
| `knowledge.js` | all (docs: PM, admin) | AI-B Q&A with sources, confidence, follow-up. Upload and approve documents |
| `agents.js` | PM, admin | Run agents (optional goal), run report, proposal queue with approve or reject |
| `admin.js` | admin, PM | Users, approval matrix (admin), contract prices, inventory |
| `audit.js` | admin, finance, PM | Audit log |

- **Idempotency in the UI:** the cart page creates one key per requisition form, and the
  invoice page creates one key per invoice form and per payment, so double clicks and
  retries are safe.

---

## 13. API reference

All endpoints are under `/api` and take and return JSON. Except for register and login they
need `Authorization: Bearer <token>`. The full schema is at `/docs`.

| Method & path | Roles | Description |
| --- | --- | --- |
| POST `/auth/register-company` | public | Register company (GSTIN, PAN) and admin |
| POST `/auth/login` | public | Returns `{token, user}` |
| POST `/auth/logout` · GET `/auth/me` | any | |
| GET / POST `/users`, PATCH `/users/{id}` | admin | List, create, change role or deactivate |
| GET `/catalogue?q=&category=` | any | Company contract catalogue |
| GET `/products` | PM, admin | All supplier products |
| PUT `/catalogue/{product_id}/prices` | PM, admin | Set contract price tiers |
| GET `/cart` · POST `/cart/items` · DELETE `/cart/items/{product_id}` | buyer, PM | Cart with backend totals |
| POST `/requisitions` (Idempotency-Key) | buyer, PM | Create from cart. 400 if budget exceeded |
| GET `/requisitions`, `/requisitions/{id}` | any | Buyers see their own only |
| GET `/approvals/pending` | any | Steps for your role |
| POST `/approvals/{req_id}/decision` | approver, finance, PM, admin | `{decision: APPROVE\|REJECT, comment}` |
| GET `/purchase-orders`, `/purchase-orders/{id}` | any | With received, damaged, accepted, backorder |
| POST `/purchase-orders/{id}/grn` | buyer, PM | `{lines:[{po_line_id, received_qty, damaged_qty}], notes}` |
| GET `/invoices`, `/invoices/{id}` | any | |
| POST `/invoices` (Idempotency-Key) | finance | Record and three-way match |
| POST `/invoices/{id}/match` | finance | Re-match |
| POST `/invoices/{id}/pay` (Idempotency-Key) | finance | Sandbox payment |
| GET `/budgets` · PUT `/budgets` | any · admin, finance | |
| GET `/approval-matrix` · PUT `/approval-matrix` | any · admin | |
| GET `/inventory` · PUT `/inventory/{product_id}` | any · PM, admin | |
| GET `/audit` | admin, finance, PM | |
| GET `/notifications` | any | For your role |
| POST `/ai/buying/recommend` | buyer, PM | AI-A `{message, cost_center?}` |
| GET / POST `/ai/rag/documents` | any · PM, admin | List · upload (multipart `title`, `file`) |
| POST `/ai/rag/documents/{id}/approve` | PM, admin | Approve and index |
| POST `/ai/rag/ask` | any | AI-B `{question}` |
| POST `/ai/agents/run` | PM, admin | AI-C `{goal?}` |
| GET `/ai/agents/proposals` | PM, admin | Actions and HITL queue |
| POST `/ai/agents/proposals/{id}/decision` | PM, admin | `{decision: APPROVE\|REJECT}` |
| GET `/health` | public | Liveness |

Error format: `{"detail": "message"}` (business errors) or the Pydantic list format (422).

---

## 14. Demo data and a guided demo

`python -m app.seed --reset` (`backend/app/seed.py`) creates:

- **Meridian Industries Private Limited** (GSTIN 27AABCM1234A1Z5): 5 users (one per role),
  10 contract products with volume tiers, budgets IT-OPS ₹25,00,000, ADMIN ₹2,00,000 and
  FACILITIES ₹3,00,000, the default approval matrix, and inventory with paper and toner below
  their reorder level.
- **Northwind Traders Private Limited**: 2 users, 3 products at *different* contract prices,
  and a confidential document. Used to show tenant isolation.
- In-flight transactions for the agents to find: a requisition stuck in approval for 3 days, an
  approved requisition whose PO is overdue and partly received (2 damaged monitors, keyboards on
  backorder), and a supplier invoice on hold.
- Both companies' policy documents, approved and indexed.

Suggested walkthrough:

1. **buyer@meridian** → Buying Assistant: "I need laptops with 16GB RAM". The assistant asks how
   many. Reply "12" and pick IT-OPS → recommendations with tier price, GST and budget fit → Add
   to cart.
2. Cart → create a requisition on **ADMIN** (₹2 lakh) → **blocked** for budget. Change to IT-OPS →
   submitted.
3. **approver** → approve. **pm** → approve. If the total is ≥ ₹5 lakh, **finance** approves
   too → PO generated, budget committed (Budgets page).
4. **buyer** → Purchase Orders → record a GRN with a damaged unit → backorder shown.
5. **finance** → Invoices → record an invoice → MATCHED → Pay (sandbox). Try a price 5 % above PO
   → ON_HOLD.
6. Any user → Knowledge Assistant: "Who must approve a requisition of ₹75,000?" → answer
   with a [S1] citation, version, confidence. As buyer@northwind, ask about laptop rebates →
   only Northwind's document is used.
7. **pm** → Operations Agents → Run → reminders executed, reorder proposals waiting. Approve
   one → a new requisition enters the normal approval flow. Check the Audit Log.

---

## 15. Extending the system

- **New business rule:** add it to the relevant `services/*.py` function. Routers and AI pick
  it up automatically because they call the same function.
- **New agent tool:** in `ai/agents/tools.py`, define a Pydantic args model with a `reason`
  field and decorate the function with `@register(name, description, Args, sensitive=...)`.
  Then add the name to an agent's `allowed_tools` in `agents.py`.
- **New agent:** write `observe()` and `fallback()` and add an `Agent(...)` to `AGENTS`.
  Optionally add routing keywords in `orchestrator._KEYWORDS`.
- **Different LLM:** change `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`. No code changes are
  needed for OpenAI-compatible providers.
- **Different embedding model:** set `EMBEDDING_MODEL`, then re-approve the documents, or rebuild
  their chunks, because the vector dimension may change.
