"""AI-B endpoints: document management (upload / approve) and question answering."""
from fastapi import APIRouter, Depends, File, Form, UploadFile

from ..ai.rag import answer, documents
from ..db import get_db
from ..models import RagQuestion
from ..security import CurrentUser, get_current_user, require_roles

router = APIRouter(prefix="/api/ai/rag", tags=["AI-B RAG assistant"])
managers = require_roles("procurement_manager", "admin")


@router.get("/documents")
def list_documents(conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return documents.list_docs(conn, user.company_id)


@router.post("/documents")
async def upload_document(title: str = Form(...), file: UploadFile = File(...),
                          conn=Depends(get_db), user: CurrentUser = Depends(managers)):
    data = await file.read()                       # python-multipart parses the form upload
    return {"document_id": documents.upload(conn, user, title, file.filename or "", data), "status": "DRAFT"}


@router.post("/documents/{doc_id}/approve")
def approve_document(doc_id: int, conn=Depends(get_db), user: CurrentUser = Depends(managers)):
    return documents.approve(conn, user, doc_id)


@router.post("/ask")
def ask(body: RagQuestion, conn=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return answer.ask(conn, user.company_id, body.question)
