"""AI Analytics for admins: token usage, latency, failures, embeddings, guardrail blocks, agent outcomes."""
from fastapi import APIRouter, Depends, Query

from ..ai import usage
from ..db import get_db
from ..security import CurrentUser, require_roles

router = APIRouter(prefix="/api/ai/analytics", tags=["AI analytics"])


@router.get("")
def analytics(days: int = Query(30, ge=1, le=365), conn=Depends(get_db),
              user: CurrentUser = Depends(require_roles("admin"))):
    return usage.summary(conn, user.company_id, days)
