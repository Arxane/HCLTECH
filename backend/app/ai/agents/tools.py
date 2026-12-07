"""Tool registry for AI-C agents.

Each tool = name + description + Pydantic argument model + Python function + `sensitive` flag.
- The argument model doubles as the JSON Schema sent to the LLM for function calling,
  and as the validator for whatever arguments the LLM sends back.
- Sensitive tools are never executed directly: they become proposals in the
  human approval queue.
- Anything not in REGISTRY (e.g. "release_payment") simply cannot be executed.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Literal

from pydantic import BaseModel, Field

from ...db import fetch_one
from ...errors import BusinessError
from ...services import matching, requisitions


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable          # func(conn, company_id, args, actor_user_id) -> dict
    sensitive: bool


REGISTRY: dict[str, Tool] = {}


def register(name: str, description: str, args_model: type[BaseModel], sensitive: bool = False):
    def deco(func):
        REGISTRY[name] = Tool(name, description, args_model, func, sensitive)
        return func
    return deco


def openai_schema(names: list[str]) -> list[dict]:
    """Function-calling definitions in the OpenAI `tools` format (also understood by Ollama)."""
    out = []
    for n in names:
        t = REGISTRY[n]
        schema = t.args_model.model_json_schema()
        schema.pop("title", None)
        out.append({"type": "function", "function": {"name": t.name, "description": t.description,
                                                     "parameters": schema}})
    return out


_ENTITY_TABLES = {"requisition": "requisitions", "purchase_order": "purchase_orders",
                  "invoice": "invoices", "product": "inventory"}


def _owned(conn, company_id: int, entity: str, entity_id: int) -> bool:
    table = _ENTITY_TABLES[entity]
    col = "product_id" if entity == "product" else "id"
    return bool(fetch_one(conn, f"SELECT 1 FROM {table} WHERE {col}=? AND company_id=?", (entity_id, company_id)))


# ---------- Safe tools (executed immediately, still audited) ----------
class ReminderArgs(BaseModel):
    role: Literal["buyer", "approver", "finance", "procurement_manager", "admin"]
    message: str = Field(min_length=5, max_length=300)
    entity: Literal["requisition", "purchase_order", "invoice", "product"]
    entity_id: int
    reason: str = Field(default="", max_length=300, description="why this action is needed")


@register("send_reminder", "Send an in-app reminder to everyone with a role about a specific record.", ReminderArgs)
def send_reminder(conn, company_id: int, args: ReminderArgs, actor_user_id=None) -> dict:
    if not _owned(conn, company_id, args.entity, args.entity_id):
        raise BusinessError(f"{args.entity} {args.entity_id} not found for this company")
    nid = conn.execute("INSERT INTO notifications (company_id, role, message, source) VALUES (?,?,?,?)",
                       (company_id, args.role, args.message, "agent")).lastrowid
    return {"notification_id": nid}


class RematchArgs(BaseModel):
    invoice_id: int
    reason: str = Field(default="", max_length=300, description="why this action is needed")


@register("rematch_invoice", "Re-run three-way matching for an invoice that is on hold.", RematchArgs)
def rematch_invoice(conn, company_id: int, args: RematchArgs, actor_user_id=None) -> dict:
    if not _owned(conn, company_id, "invoice", args.invoice_id):
        raise BusinessError(f"invoice {args.invoice_id} not found for this company")
    return {"matched": matching.three_way_match(conn, args.invoice_id)["matched"]}


# ---------- Sensitive tools (require human approval) ----------
class ReorderArgs(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=10000)
    cost_center: str = Field(min_length=2, max_length=50)
    reason: str = Field(default="", max_length=300, description="why this action is needed")


@register("create_reorder_requisition",
          "Create a purchase requisition to replenish a product that is below its reorder level.",
          ReorderArgs, sensitive=True)
def create_reorder_requisition(conn, company_id: int, args: ReorderArgs, actor_user_id=None) -> dict:
    inv = fetch_one(conn, "SELECT i.*, p.lead_time_days FROM inventory i JOIN products p ON p.id=i.product_id "
                          "WHERE i.company_id=? AND i.product_id=?", (company_id, args.product_id))
    if not inv:
        raise BusinessError("Product is not tracked in this company's inventory")
    header = {"cost_center": args.cost_center, "delivery_location": "Central stores",
              "required_date": date.today() + timedelta(days=inv["lead_time_days"] + 7),
              "justification": f"Auto-reorder proposed by Reorder Agent and approved by a human. {args.reason}"}
    # Same path as a manual requisition: pricing, budget check and approval matrix all apply.
    req_id = requisitions.create(conn, company_id, actor_user_id, header, [(args.product_id, args.quantity)])
    return {"requisition_id": req_id}
