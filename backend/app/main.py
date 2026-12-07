"""FastAPI application entry point.

Run:  uvicorn app.main:app --reload      (from the backend/ folder)
Serves the REST API under /api and the vanilla-JS frontend at /.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .ai.agents import scheduler
from .ai.llm import LLMUnavailable
from .config import settings
from .db import init_db
from .errors import BusinessError
from .routers import (admin, ai_agents, ai_analytics, ai_buying, ai_rag, auth, catalogue, invoices, orders,
                      requisitions)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="ProcureHub", version="1.0", lifespan=lifespan)


@app.exception_handler(BusinessError)
async def business_error(_: Request, exc: BusinessError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(LLMUnavailable)
async def llm_unavailable(_: Request, exc: LLMUnavailable):
    # AI is optional: the manual procurement workflow keeps working.
    return JSONResponse(status_code=503, content={
        "detail": "AI service is unavailable right now. Please use the manual catalogue and workflow.",
        "reason": str(exc)})


for r in (auth, catalogue, requisitions, orders, invoices, admin, ai_buying, ai_rag, ai_agents, ai_analytics):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.mount("/", StaticFiles(directory=settings.FRONTEND_DIR, html=True), name="frontend")
