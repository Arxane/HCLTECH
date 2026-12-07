# ProcureHub — AI-Powered B2B Procurement Portal

A procurement portal covering the whole flow from company registration to supplier payment:
catalogue → cart → requisition → budget check → approvals → purchase order → goods receipt →
supplier invoice → three-way match → sandbox payment. It also has three AI modules:

- **AI-A** Smart Buying Assistant
- **AI-B** RAG Knowledge Assistant
- **AI-C** Operations Agents

**Stack:** FastAPI · SQLite · Pydantic · vanilla HTML/CSS/JS · FAISS · Sentence Transformers ·
a local LLM through **Ollama** (or any other OpenAI-compatible API).

## Quick start (Windows, from the repository root)

```bash
# 1. Python environment (CPU-only PyTorch keeps the download small)
python -m venv .venv
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r backend\requirements.txt

# 2. Local LLM
ollama pull qwen2.5:3b        # any Ollama model that supports tool calling
ollama serve                  # skip this if the Ollama app is already running

# 3. Demo data, then the server
cd backend
..\.venv\Scripts\python -m app.seed --reset
..\.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open <http://localhost:8000>. Every demo password is `Password@123`:

| Email | Role |
| --- | --- |
| `buyer@meridian.example` | buyer |
| `approver@meridian.example` | approver |
| `pm@meridian.example` | procurement manager |
| `finance@meridian.example` | finance |
| `admin@meridian.example` | admin |
| `buyer@northwind.example` | buyer (a second company, to show tenant isolation) |

Interactive API docs are at <http://localhost:8000/docs>.

**See [DOCUMENTATION.md](DOCUMENTATION.md) for the full documentation.** It covers the
architecture, where each technology is used and how, the data model, the workflows, the AI
modules, security, the API reference and configuration.
