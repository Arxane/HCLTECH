"""AI-A endpoint: Smart Buying Assistant."""
from fastapi import APIRouter, Depends

from ..ai import buying_assistant
from ..db import get_db
from ..models import BuyingRequest
from ..security import CurrentUser, require_roles

router = APIRouter(prefix="/api/ai/buying", tags=["AI-A buying assistant"])


@router.post("/recommend")
def recommend(body: BuyingRequest, conn=Depends(get_db),
              user: CurrentUser = Depends(require_roles("buyer", "procurement_manager"))):
    return buying_assistant.recommend(conn, user.company_id, body.message, body.cost_center)
