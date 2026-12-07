"""Application settings, read once from environment variables."""
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]          # repository root


class Settings:
    DATA_DIR = Path(os.getenv("DATA_DIR", ROOT_DIR / "data"))
    DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "procurehub.db"))
    DOCS_DIR = DATA_DIR / "documents"                    # uploaded PDF / Markdown files
    FAISS_DIR = DATA_DIR / "faiss"                       # one FAISS index per company
    FRONTEND_DIR = ROOT_DIR / "frontend"

    SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))

    # LLM: any OpenAI-compatible endpoint. Default = local Ollama (`ollama serve`),
    # which serves the OpenAI API at /v1 and needs no API key.
    # Set LLM_BASE_URL="" to switch AI off (the procurement workflow keeps working).
    LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    LLM_API_KEY = os.getenv("LLM_API_KEY", "")          # empty for Ollama
    LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:3b")     # Ollama model with tool-calling support
                                                         # (qwen2.5, llama3.1, mistral-nemo, ...)
    LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "120"))  # local models on CPU can be slow
    # AI analytics: optional price per 1,000 tokens (0 for a local Ollama model)
    LLM_COST_PER_1K_PROMPT = float(os.getenv("LLM_COST_PER_1K_PROMPT", "0"))
    LLM_COST_PER_1K_COMPLETION = float(os.getenv("LLM_COST_PER_1K_COMPLETION", "0"))
    LLM_COST_CURRENCY = os.getenv("LLM_COST_CURRENCY", "USD")

    # RAG
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    RAG_TOP_K = int(os.getenv("RAG_TOP_K", "5"))
    RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.30"))  # cosine similarity threshold

    # Agents
    AGENT_SCHEDULE_MINUTES = int(os.getenv("AGENT_SCHEDULE_MINUTES", "0"))  # 0 = scheduler off
    AGENT_STALE_APPROVAL_HOURS = int(os.getenv("AGENT_STALE_APPROVAL_HOURS", "24"))
    AGENT_MAX_ACTIONS = int(os.getenv("AGENT_MAX_ACTIONS", "5"))           # per agent per run


settings = Settings()
for d in (settings.DATA_DIR, settings.DOCS_DIR, settings.FAISS_DIR):
    d.mkdir(parents=True, exist_ok=True)
