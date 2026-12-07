"""FAISS vector store — one index file per company (tenant isolation).

The source of truth is SQLite (doc_chunks.embedding). The FAISS index is a
rebuildable cache holding only chunks of APPROVED (current-version) documents.
Index type: IndexIDMap(IndexFlatIP) -> exact inner-product search; ids are doc_chunks.id.
"""
import numpy as np

from ...config import settings
from ...db import fetch_all
from ..llm import LLMUnavailable


def _faiss():
    try:
        import faiss                  # lazy: the app starts even if faiss-cpu is missing
        return faiss
    except ImportError as e:
        raise LLMUnavailable("faiss-cpu is not installed") from e


def _path(company_id: int):
    return settings.FAISS_DIR / f"company_{company_id}.index"


def rebuild(conn, company_id: int) -> int:
    faiss = _faiss()
    rows = fetch_all(conn, "SELECT c.id, c.embedding FROM doc_chunks c JOIN documents d ON d.id=c.document_id "
                           "WHERE c.company_id=? AND d.company_id=? AND d.status='APPROVED'",
                     (company_id, company_id))
    path = _path(company_id)
    if not rows:
        path.unlink(missing_ok=True)
        return 0
    vecs = np.vstack([np.frombuffer(r["embedding"], dtype="float32") for r in rows])
    index = faiss.IndexIDMap(faiss.IndexFlatIP(vecs.shape[1]))
    index.add_with_ids(vecs, np.array([r["id"] for r in rows], dtype="int64"))
    faiss.write_index(index, str(path))
    return len(rows)


def search(company_id: int, query_vec: np.ndarray, k: int) -> list[tuple[int, float]]:
    """Return [(chunk_id, cosine_score)] from this company's index only."""
    faiss = _faiss()
    path = _path(company_id)
    if not path.exists():
        return []
    index = faiss.read_index(str(path))
    scores, ids = index.search(query_vec.reshape(1, -1).astype("float32"), k)
    return [(int(i), float(sc)) for i, sc in zip(ids[0], scores[0]) if i != -1]
