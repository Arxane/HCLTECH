"""AI analytics: record every AI call and summarise usage for admins.

Recording uses its own short-lived connection (autocommit), so a usage row is
kept even when the business request later fails or rolls back. Recording never
raises: analytics must not break an AI feature.
"""
import logging

from ..config import settings
from ..db import connect, fetch_all, fetch_one

log = logging.getLogger("procurehub.ai_usage")


def record(company_id, module: str, operation: str, kind: str, status: str, *, model=None,
           prompt_tokens: int = 0, completion_tokens: int = 0, items: int = 0, latency_ms: int = 0,
           error: str | None = None) -> int | None:
    try:
        conn = connect()
        try:
            return conn.execute(
                "INSERT INTO ai_usage (company_id, module, operation, kind, model, prompt_tokens, completion_tokens, "
                "items, latency_ms, status, error) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (company_id, module, operation, kind, model, int(prompt_tokens or 0), int(completion_tokens or 0),
                 int(items or 0), int(latency_ms or 0), status, (error or None) and error[:300])).lastrowid
        finally:
            conn.close()
    except Exception as e:                       # never let analytics break the AI call
        log.warning("could not record AI usage: %s", e)
        return None


def mark(usage_id: int | None, status: str, error: str | None = None) -> None:
    """Change the status of a recorded call, e.g. to invalid_output after Pydantic validation fails."""
    if usage_id is None:
        return
    try:
        conn = connect()
        try:
            conn.execute("UPDATE ai_usage SET status=?, error=? WHERE id=?", (status, (error or "")[:300], usage_id))
        finally:
            conn.close()
    except Exception as e:
        log.warning("could not update AI usage: %s", e)


def _cost(prompt: int, completion: int) -> float:
    return round(prompt / 1000 * settings.LLM_COST_PER_1K_PROMPT
                 + completion / 1000 * settings.LLM_COST_PER_1K_COMPLETION, 4)


def summary(conn, company_id: int, days: int) -> dict:
    since = f"-{days} days"
    where = "company_id=? AND created_at >= datetime('now', ?)"
    p = (company_id, since)

    llm = fetch_one(conn, f"""
        SELECT COUNT(*) AS calls,
               SUM(status='ok') AS ok, SUM(status='error') AS errors, SUM(status='invalid_output') AS invalid_outputs,
               COALESCE(SUM(prompt_tokens),0) AS prompt_tokens, COALESCE(SUM(completion_tokens),0) AS completion_tokens,
               CAST(COALESCE(AVG(CASE WHEN status<>'error' THEN latency_ms END),0) AS INTEGER) AS avg_latency_ms,
               COALESCE(MAX(latency_ms),0) AS max_latency_ms
        FROM ai_usage WHERE kind='llm' AND {where}""", p)
    emb = fetch_one(conn, f"""
        SELECT COUNT(*) AS calls, COALESCE(SUM(items),0) AS texts, COALESCE(SUM(prompt_tokens),0) AS tokens,
               CAST(COALESCE(AVG(latency_ms),0) AS INTEGER) AS avg_latency_ms
        FROM ai_usage WHERE kind='embedding' AND {where}""", p)
    blocks = conn.execute(f"SELECT COUNT(*) FROM ai_usage WHERE kind='guardrail' AND {where}", p).fetchone()[0]

    calls = llm["calls"] or 0
    llm = {k: (v or 0) for k, v in llm.items()}
    llm["total_tokens"] = llm["prompt_tokens"] + llm["completion_tokens"]
    llm["failure_rate_pct"] = round(100 * (llm["errors"] + llm["invalid_outputs"]) / calls, 1) if calls else 0.0
    llm["est_cost"] = _cost(llm["prompt_tokens"], llm["completion_tokens"])

    by_operation = fetch_all(conn, f"""
        SELECT module, operation, kind, COUNT(*) AS calls,
               SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens, SUM(items) AS items,
               CAST(AVG(latency_ms) AS INTEGER) AS avg_latency_ms,
               SUM(status='error') AS errors, SUM(status='invalid_output') AS invalid_outputs,
               SUM(status='blocked') AS blocked
        FROM ai_usage WHERE {where} GROUP BY module, operation, kind ORDER BY module, operation""", p)
    for r in by_operation:
        r["est_cost"] = _cost(r["prompt_tokens"], r["completion_tokens"]) if r["kind"] == "llm" else 0.0

    daily = fetch_all(conn, f"""
        SELECT date(created_at) AS day, COUNT(*) AS calls,
               SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens,
               SUM(status IN ('error','invalid_output')) AS failures
        FROM ai_usage WHERE kind='llm' AND {where} GROUP BY day ORDER BY day""", p)

    agents = fetch_all(conn, """
        SELECT agent, status, COUNT(*) AS count FROM agent_proposals
        WHERE company_id=? AND created_at >= datetime('now', ?) GROUP BY agent, status ORDER BY agent, status""", p)

    recent = fetch_all(conn, """
        SELECT created_at, module, operation, kind, model, prompt_tokens, completion_tokens, items, latency_ms,
               status, error FROM ai_usage WHERE company_id=? ORDER BY id DESC LIMIT 50""", (company_id,))

    return {"days": days, "llm_model": settings.LLM_MODEL, "llm_enabled": bool(settings.LLM_BASE_URL),
            "embedding_model": settings.EMBEDDING_MODEL, "cost_currency": settings.LLM_COST_CURRENCY,
            "cost_configured": bool(settings.LLM_COST_PER_1K_PROMPT or settings.LLM_COST_PER_1K_COMPLETION),
            "llm": llm, "embeddings": emb, "guardrail_blocks": blocks,
            "by_operation": by_operation, "daily": daily, "agent_outcomes": agents, "recent": recent}
