"""Sentence Transformers embeddings (all-MiniLM-L6-v2, 384-dim, runs on PyTorch).

Vectors are L2-normalised with NumPy so that FAISS inner product == cosine similarity.
The model is loaded lazily on first use (first call downloads it from Hugging Face).
"""
import numpy as np

from ...config import settings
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


def embed(texts: list[str]) -> np.ndarray:
    vecs = _get_model().encode(texts, convert_to_numpy=True, show_progress_bar=False).astype("float32")
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.clip(norms, 1e-12, None)
