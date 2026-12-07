"""Sentence Transformers embeddings (all-MiniLM-L6-v2, 384-dim, runs on PyTorch).

Vectors are L2-normalised with NumPy so that FAISS inner product == cosine similarity.
The model is loaded lazily on first use (first call downloads it from Hugging Face).
"""
import time

import numpy as np

from ...config import settings
from .. import usage
from ..llm import LLMUnavailable

_model = None


def _get_model():
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer   # heavy import, done once
            _model = SentenceTransformer(settings.EMBEDDING_MODEL, device="cpu")
        except Exception as e:                                       # not installed / no download
            raise LLMUnavailable(f"Embedding model unavailable: {e}") from e
    return _model


def _count_tokens(model, texts: list[str]) -> int:
    """Tokens actually embedded (the model truncates at max_seq_length)."""
    try:
        ids = model.tokenizer(texts)["input_ids"]
        return sum(min(len(x), model.max_seq_length) for x in ids)
    except Exception:
        return 0


def embed(texts: list[str], company_id: int | None = None, operation: str = "embed") -> np.ndarray:
    model = _get_model()
    started = time.perf_counter()
    vecs = model.encode(texts, convert_to_numpy=True, show_progress_bar=False).astype("float32")
    usage.record(company_id, "rag", operation, "embedding", "ok", model=settings.EMBEDDING_MODEL,
                 prompt_tokens=_count_tokens(model, texts), items=len(texts),
                 latency_ms=(time.perf_counter() - started) * 1000)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.clip(norms, 1e-12, None)
