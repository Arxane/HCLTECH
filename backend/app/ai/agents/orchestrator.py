"""Custom Python orchestrator for AI-C agents.

goal / scheduled event
  -> route to agents (keywords, else LLM routing, else all agents)
  -> each agent observes (read-only SQL)
  -> LLM function calling proposes tool calls (fallback: rule-based)
  -> guardrails: tool must be registered AND allowed for that agent,
                 arguments validated by Pydantic, max actions per run, no duplicates
  -> sensitive tool  -> human approval queue (agent_proposals PENDING)
     safe tool       -> executed now
     unsafe/unknown  -> rejected
  -> every outcome is written to the audit log
"""
import json

from pydantic import BaseModel, ValidationError

from ... import audit
from ...config import settings
from ...db import fetch_all, fetch_one, transaction
from ...errors import BusinessError, NotFound
from .. import guardrails, llm
from .agents import AGENTS, Agent
from .tools import REGISTRY, openai_schema

_KEYWORDS = {
    "approval": ("approv", "pending", "stuck", "waiting"),
    "reorder": ("reorder", "stock", "inventory", "replenish"),
    "invoice": ("invoice", "hold", "match", "payment"),
    "delivery": ("deliver", "overdue", "backorder", "shipment", "late"),
}


class Routing(BaseModel):
    agents: list[str]


def route(goal: str | None, company_id: int | None = None) -> list[Agent]:
    if not goal:
        return list(AGENTS.values())
    g = goal.lower()
    names = [n for n, kws in _KEYWORDS.items() if any(k in g for k in kws)]
    if not names:
        try:
            out = llm.chat_json([
                {"role": "system", "content": "Pick which procurement agents should handle the goal. Agents: "
                 + "; ".join(f"{a.name}: {a.description}" for a in AGENTS.values())
                 + ' Return ONLY JSON {"agents": ["name", ...]}. ' + guardrails.DATA_RULE},
                {"role": "user", "content": guardrails.wrap("user_input", goal)}], Routing,
                company_id=company_id, module="agents", operation="route")
            names = [n for n in out.agents if n in AGENTS]          # LLM output validated against known agents
        except llm.LLMUnavailable:
            names = []
    return [AGENTS[n] for n in names] or list(AGENTS.values())


def plan(agent: Agent, observations: list[dict], goal: str | None,
         company_id: int | None = None) -> tuple[list[dict], str]:
    """Ask the LLM (function calling) which tools to call. Returns (calls, planner)."""
    system = (f"You are the {agent.name} agent of a procurement system. {agent.description} "
              "For each observation that needs action, call exactly one of the provided tools with correct "
              "arguments copied from the observation, and fill 'reason'. Do not invent ids. "
              + guardrails.DATA_RULE)
    user = guardrails.wrap("observations", json.dumps(observations, default=str))
    if goal:
        user += "\n" + guardrails.wrap("user_input", goal)
    try:
        msg = llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                       tools=openai_schema(agent.allowed_tools),
                       company_id=company_id, module="agents", operation=f"plan:{agent.name}")
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args or "{}")
            calls.append({"name": fn.get("name", ""), "arguments": args})
        if calls:
            return calls, "llm"
    except (llm.LLMUnavailable, json.JSONDecodeError):
        pass
    return agent.fallback(observations), "rules"


def _is_duplicate(conn, company_id: int, tool: str, args: dict) -> bool:
    """Same action (ignoring free text) still pending, or already executed in the last 24h."""
    def key(a: dict) -> dict:
        return {k: v for k, v in a.items() if k not in ("message", "reason")}
    rows = fetch_all(conn, "SELECT args FROM agent_proposals WHERE company_id=? AND tool=? AND "
                           "(status='PENDING' OR (status='EXECUTED' AND created_at >= datetime('now','-1 day')))",
                     (company_id, tool))
    return any(key(json.loads(r["args"])) == key(args) for r in rows)


def handle(conn, company_id: int, agent: Agent, call: dict) -> dict:
    name, raw_args = call.get("name", ""), call.get("arguments", {})
    actor = f"agent:{agent.name}"
    tool = REGISTRY.get(name)
    if tool is None or name not in agent.allowed_tools:
        audit.log(conn, company_id, "AGENT", actor, "AGENT_TOOL_REJECTED", "tool", name,
                  {"reason": "unsafe or unauthorised tool", "arguments": raw_args})
        return {"tool": name, "status": "REJECTED_UNSAFE_TOOL"}
    try:
        args = tool.args_model.model_validate(raw_args)
    except ValidationError as e:
        audit.log(conn, company_id, "AGENT", actor, "AGENT_ARGS_INVALID", "tool", name,
                  {"arguments": raw_args, "errors": e.errors(include_url=False)})
        return {"tool": name, "status": "INVALID_ARGUMENTS"}
    args_json = json.dumps(args.model_dump(), sort_keys=True)
    if _is_duplicate(conn, company_id, name, args.model_dump()):
        return {"tool": name, "status": "SKIPPED_DUPLICATE", "arguments": args.model_dump()}

    if tool.sensitive:                                      # Human-in-the-loop
        with transaction(conn):
            pid = conn.execute("INSERT INTO agent_proposals (company_id, agent, tool, args, reason, status) "
                               "VALUES (?,?,?,?,?, 'PENDING')",
                               (company_id, agent.name, name, args_json, args.reason)).lastrowid
            audit.log(conn, company_id, "AGENT", actor, "AGENT_PROPOSED", "agent_proposal", pid, args.model_dump())
        return {"tool": name, "status": "PENDING_HUMAN_APPROVAL", "proposal_id": pid, "arguments": args.model_dump()}

    try:                                                    # safe tool: execute now
        with transaction(conn):
            result = tool.func(conn, company_id, args, None)
            pid = conn.execute("INSERT INTO agent_proposals (company_id, agent, tool, args, reason, status, result) "
                               "VALUES (?,?,?,?,?, 'EXECUTED', ?)",
                               (company_id, agent.name, name, args_json, args.reason, json.dumps(result))).lastrowid
            audit.log(conn, company_id, "AGENT", actor, "AGENT_ACTION_EXECUTED", "agent_proposal", pid,
                      {"tool": name, "arguments": args.model_dump(), "result": result})
        return {"tool": name, "status": "EXECUTED", "result": result, "arguments": args.model_dump()}
    except BusinessError as e:
        audit.log(conn, company_id, "AGENT", actor, "AGENT_ACTION_FAILED", "tool", name, {"error": e.message})
        return {"tool": name, "status": "FAILED", "error": e.message}


def run(conn, company_id: int, goal: str | None = None) -> dict:
    if goal:
        goal = guardrails.screen_input(goal, max_len=500, company_id=company_id, module="agents")
    report = []
    for agent in route(goal, company_id):
        observations = agent.observe(conn, company_id)
        if not observations:
            report.append({"agent": agent.name, "observations": 0, "planner": None, "actions": []})
            continue
        calls, planner = plan(agent, observations, goal, company_id)
        actions = [handle(conn, company_id, agent, c) for c in calls[:settings.AGENT_MAX_ACTIONS]]
        report.append({"agent": agent.name, "observations": len(observations), "planner": planner,
                       "actions": actions})
    return {"goal": goal, "agents": report}


# ---------- Human approval queue ----------
def list_proposals(conn, company_id: int) -> list[dict]:
    rows = fetch_all(conn, "SELECT ap.*, u.name AS decided_by_name FROM agent_proposals ap "
                           "LEFT JOIN users u ON u.id=ap.decided_by WHERE ap.company_id=? ORDER BY ap.id DESC LIMIT 100",
                     (company_id,))
    for r in rows:
        r["args"] = json.loads(r["args"])
        r["sensitive"] = REGISTRY[r["tool"]].sensitive if r["tool"] in REGISTRY else True
    return rows


def decide(conn, user, proposal_id: int, decision: str) -> dict:
    p = fetch_one(conn, "SELECT * FROM agent_proposals WHERE id=? AND company_id=?", (proposal_id, user.company_id))
    if not p:
        raise NotFound("Proposal not found")
    if p["status"] != "PENDING":
        raise BusinessError(f"Proposal is already {p['status']}")
    if decision == "REJECT":
        with transaction(conn):
            conn.execute("UPDATE agent_proposals SET status='REJECTED', decided_by=?, decided_at=CURRENT_TIMESTAMP "
                         "WHERE id=?", (user.id, proposal_id))
            audit.log_user(conn, user, "AGENT_PROPOSAL_REJECTED", "agent_proposal", proposal_id)
        return {"status": "REJECTED"}

    tool = REGISTRY[p["tool"]]
    args = tool.args_model.model_validate(json.loads(p["args"]))          # re-validate before executing
    try:
        with transaction(conn):
            result = tool.func(conn, user.company_id, args, user.id)
            conn.execute("UPDATE agent_proposals SET status='EXECUTED', result=?, decided_by=?, "
                         "decided_at=CURRENT_TIMESTAMP WHERE id=?", (json.dumps(result), user.id, proposal_id))
            audit.log_user(conn, user, "AGENT_PROPOSAL_APPROVED", "agent_proposal", proposal_id,
                           {"tool": p["tool"], "result": result})
        return {"status": "EXECUTED", "result": result}
    except BusinessError as e:                       # e.g. budget exceeded -> blocked like any requisition
        with transaction(conn):
            conn.execute("UPDATE agent_proposals SET status='FAILED', result=?, decided_by=?, "
                         "decided_at=CURRENT_TIMESTAMP WHERE id=?", (json.dumps({"error": e.message}), user.id,
                                                                     proposal_id))
            audit.log_user(conn, user, "AGENT_PROPOSAL_FAILED", "agent_proposal", proposal_id, {"error": e.message})
        return {"status": "FAILED", "error": e.message}
