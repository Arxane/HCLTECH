"""AI-C endpoints: run agents, human approval queue for proposals."""
from fastapi import APIRouter, Depends

from ..ai.agents import orchestrator
from ..db import get_db
from ..models import AgentRunRequest, ProposalDecision
from ..security import CurrentUser, require_roles

router = APIRouter(prefix="/api/ai/agents", tags=["AI-C operations agents"])
managers = require_roles("procurement_manager", "admin")


@router.post("/run")
def run_agents(body: AgentRunRequest, conn=Depends(get_db), user: CurrentUser = Depends(managers)):
    return orchestrator.run(conn, user.company_id, body.goal)


@router.get("/proposals")
def proposals(conn=Depends(get_db), user: CurrentUser = Depends(managers)):
    return orchestrator.list_proposals(conn, user.company_id)


@router.post("/proposals/{proposal_id}/decision")
def decide(proposal_id: int, body: ProposalDecision, conn=Depends(get_db), user: CurrentUser = Depends(managers)):
    return orchestrator.decide(conn, user, proposal_id, body.decision)
