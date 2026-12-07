"""Audit trail: every state-changing action (human or agent) writes one row."""
import json


def log(conn, company_id, actor_type: str, actor: str, action: str,
        entity: str | None = None, entity_id=None, details: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_log (company_id, actor_type, actor, action, entity, entity_id, details) "
        "VALUES (?,?,?,?,?,?,?)",
        (company_id, actor_type, actor, action, entity,
         None if entity_id is None else str(entity_id), json.dumps(details or {}, default=str)),
    )


def log_user(conn, user, action, entity=None, entity_id=None, details=None) -> None:
    log(conn, user.company_id, "USER", f"{user.email} ({user.role})", action, entity, entity_id, details)
