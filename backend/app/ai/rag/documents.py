"""Version-controlled document store for RAG.

upload  -> file saved under data/documents/<company_id>/, row status DRAFT, version = previous + 1
approve -> text extracted, chunked, embedded and stored; older versions of the
           same title become ARCHIVED; the company's FAISS index is rebuilt.
Only APPROVED documents are ever searched.
"""
import re
from datetime import datetime
from pathlib import Path

from ... import audit
from ...config import settings
from ...db import fetch_all, fetch_one, transaction
from ...errors import BusinessError, NotFound
from . import embeddings, ingest, store

MAX_BYTES = 10 * 1024 * 1024


def list_docs(conn, company_id: int) -> list[dict]:
    return fetch_all(conn, "SELECT d.id, d.title, d.version, d.status, d.filename, d.created_at, "
                           "(SELECT COUNT(*) FROM doc_chunks c WHERE c.document_id=d.id) AS chunks "
                           "FROM documents d WHERE d.company_id=? ORDER BY d.title, d.version DESC", (company_id,))


def upload(conn, user, title: str, filename: str, data: bytes) -> int:
    suffix = Path(filename).suffix.lower()
    if suffix not in ingest.ALLOWED_SUFFIXES:
        raise BusinessError("Only PDF and Markdown documents are accepted")
    if not data or len(data) > MAX_BYTES:
        raise BusinessError("File is empty or larger than 10 MB")
    title = title.strip()[:200]
    if not title:
        raise BusinessError("Title is required")
    with transaction(conn):
        version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM documents WHERE company_id=? AND title=?",
                               (user.company_id, title)).fetchone()[0]
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)
        rel = f"{user.company_id}/{title_slug(title)}_v{version}_{safe}"
        path = settings.DOCS_DIR / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        doc_id = conn.execute("INSERT INTO documents (company_id, title, version, filename, status, uploaded_by) "
                              "VALUES (?,?,?,?,?,?)", (user.company_id, title, version, rel, "DRAFT", user.id)).lastrowid
        audit.log_user(conn, user, "DOCUMENT_UPLOADED", "document", doc_id, {"title": title, "version": version})
    return doc_id


def title_slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50]


def approve(conn, user, doc_id: int) -> dict:
    doc = fetch_one(conn, "SELECT * FROM documents WHERE id=? AND company_id=?", (doc_id, user.company_id))
    if not doc:
        raise NotFound("Document not found")
    if doc["status"] != "DRAFT":
        raise BusinessError(f"Document is {doc['status']}, only DRAFT documents can be approved")
    return index_document(conn, doc, approver_id=user.id, actor=user)


def index_document(conn, doc: dict, approver_id: int | None, actor=None) -> dict:
    text = ingest.extract_text(settings.DOCS_DIR / doc["filename"])
    chunks = ingest.chunk_text(text)
    if not chunks:
        raise BusinessError("No text could be extracted from this document")
    vectors = embeddings.embed(chunks, company_id=doc["company_id"], operation="embed_document")                       # slow part: outside the DB transaction
    with transaction(conn):
        conn.execute("UPDATE documents SET status='ARCHIVED' WHERE company_id=? AND title=? AND status='APPROVED'",
                     (doc["company_id"], doc["title"]))
        for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
            conn.execute("INSERT INTO doc_chunks (document_id, company_id, chunk_index, text, embedding) "
                         "VALUES (?,?,?,?,?)", (doc["id"], doc["company_id"], i, chunk, vec.tobytes()))
        conn.execute("UPDATE documents SET status='APPROVED', approved_by=? WHERE id=?", (approver_id, doc["id"]))
        details = {"title": doc["title"], "version": doc["version"], "chunks": len(chunks),
                   "approved_at": datetime.now().isoformat(timespec="seconds")}
        if actor:
            audit.log_user(conn, actor, "DOCUMENT_APPROVED", "document", doc["id"], details)
        else:
            audit.log(conn, doc["company_id"], "SYSTEM", "seed", "DOCUMENT_APPROVED", "document", doc["id"], details)
    store.rebuild(conn, doc["company_id"])
    return {"document_id": doc["id"], "chunks": len(chunks)}
