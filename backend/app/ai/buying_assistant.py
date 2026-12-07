"""AI-A — Smart Buying Assistant.

Flow (matches the design diagram):
  buyer text -> LLM extracts requirements (JSON, Pydantic-validated)
  -> complete? no  -> return a clarifying question
               yes -> search the company's contract catalogue (SQLite)
  -> backend code calculates price tiers, GST, stock, lead time, budget (Decimal)
  -> LLM only *explains* the already-computed recommendation
The LLM never produces prices, totals or product IDs that we trust.
"""
import json
import re
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from ..money import D, s
from ..services import budget, pricing
from . import guardrails, llm


# ---------- Structured output schemas (AI output validation) ----------
class RequirementItem(BaseModel):
    product_type: str = Field(min_length=1, max_length=100)
    quantity: int | None = Field(default=None, ge=1, le=100000)
    specifications: list[str] = Field(default_factory=list, max_length=10)
    max_unit_price: Decimal | None = Field(default=None, ge=0)

    @field_validator("specifications", mode="before")
    @classmethod
    def none_to_list(cls, v):
        return v or []


class ExtractedRequirements(BaseModel):
    items: list[RequirementItem] = Field(default_factory=list, max_length=10)
    required_by: date | None = None
    missing_information: list[str] = Field(default_factory=list)
    clarifying_question: str | None = Field(default=None, max_length=300)

    @field_validator("items", "missing_information", mode="before")
    @classmethod
    def none_to_list(cls, v):
        return v or []


class Explanation(BaseModel):
    explanation: str = Field(min_length=1, max_length=2000)


EXTRACT_PROMPT = """You extract purchase requirements for a B2B procurement portal.
Return ONLY a JSON object with exactly these keys:
{"items": [{"product_type": "short product name, e.g. laptop", "quantity": integer or null,
            "specifications": ["e.g. 16GB RAM", "i7"], "max_unit_price": number or null}],
 "required_by": "YYYY-MM-DD" or null,
 "missing_information": ["what is still unknown"],
 "clarifying_question": "one short question to the buyer" or null}
Rules:
- A number written next to a product is its quantity ("12 monitors" -> quantity 12).
- Never invent a quantity: if none is stated for a product, set it to null.
- Only set required_by if the buyer states a date. Do not calculate prices.
Example input: "Need 5 ergonomic chairs and 20 reams of A4 paper, also a water dispenser"
Example output: {"items": [{"product_type": "chair", "quantity": 5, "specifications": ["ergonomic"], "max_unit_price": null},
 {"product_type": "A4 paper", "quantity": 20, "specifications": [], "max_unit_price": null},
 {"product_type": "water dispenser", "quantity": null, "specifications": [], "max_unit_price": null}],
 "required_by": null, "missing_information": ["quantity of water dispensers"],
 "clarifying_question": "How many water dispensers do you need?"}
Today is %s.
""" + guardrails.DATA_RULE

EXPLAIN_PROMPT = """You explain product recommendations to a corporate buyer in 3-6 short sentences.
All numbers in the observations were calculated by the system: repeat them exactly, never compute new ones.
Mention stock or delivery problems and whether the purchase fits the budget.
Return ONLY JSON: {"explanation": "..."}.
""" + guardrails.DATA_RULE

_STOP = {"need", "want", "with", "and", "for", "the", "some", "new", "our", "office", "team", "please", "buy"}


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if len(w) >= 2 and w not in _STOP}


def extract(message: str, company_id: int | None = None) -> ExtractedRequirements:
    return llm.chat_json([
        {"role": "system", "content": EXTRACT_PROMPT % date.today().isoformat()},
        {"role": "user", "content": guardrails.wrap("user_input", message)},
    ], ExtractedRequirements, company_id=company_id, module="buying", operation="extract")


def search(products: list[dict], item: RequirementItem) -> list[dict]:
    """Keyword match against the company's contract catalogue."""
    type_tokens, spec_tokens = _tokens(item.product_type), _tokens(" ".join(item.specifications))
    scored = []
    for p in products:
        text = _tokens(f"{p['name']} {p['category']} {json.dumps(p['specs'])}")
        if not type_tokens & text:
            continue
        scored.append((len(type_tokens & text) * 2 + len(spec_tokens & text), p))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:3]]


def evaluate(conn, company_id: int, item: RequirementItem, product: dict, required_by: date | None) -> dict:
    """All business numbers come from backend code here."""
    line = pricing.price_line(conn, company_id, product["id"], item.quantity)
    eta = date.today() + timedelta(days=product["lead_time_days"])
    warnings = []
    product_tokens = _tokens(f"{product['name']} {json.dumps(product['specs'])}")
    for spec in item.specifications:
        if not _tokens(spec) <= product_tokens:
            warnings.append(f"does not match requested spec '{spec}'")
    if not line["in_stock"]:
        warnings.append(f"only {product['stock_qty']} in supplier stock")
    if required_by and eta > required_by:
        warnings.append(f"earliest delivery {eta.isoformat()} is after {required_by.isoformat()}")
    if item.max_unit_price is not None and D(line["unit_price"]) > item.max_unit_price:
        warnings.append(f"unit price {line['unit_price']} is above the requested {s(item.max_unit_price)}")
    return {**line, "supplier_name": product["supplier_name"], "specs": product["specs"],
            "expected_delivery": eta.isoformat(), "warnings": warnings}


def recommend(conn, company_id: int, message: str, cost_center: str | None) -> dict:
    message = guardrails.screen_input(message, company_id=company_id, module="buying")
    req = extract(message, company_id)                                   # raises llm.LLMUnavailable

    if req.required_by and req.required_by <= date.today():   # small models sometimes invent "today"
        req.required_by = None
    incomplete = [i for i in req.items if i.quantity is None]
    if not req.items or incomplete:
        # The completeness rule is enforced by code: a missing quantity is always what we ask for.
        question = (f"How many {incomplete[0].product_type} do you need?" if incomplete
                    else req.clarifying_question or "What products do you need, and how many?")
        return {"status": "NEEDS_CLARIFICATION", "question": question, "requirements": req.model_dump(mode="json")}

    products = pricing.catalogue(conn, company_id)
    results, total = [], D(0)
    for item in req.items:
        options = [evaluate(conn, company_id, item, p, req.required_by) for p in search(products, item)]
        options.sort(key=lambda o: (len(o["warnings"]), D(o["line_total"])))   # fewest problems, then cheapest
        if options:
            total += D(options[0]["line_total"])
        results.append({"requirement": item.model_dump(mode="json"), "options": options})

    budget_info = None
    if cost_center:
        b = budget.get(conn, company_id, cost_center)
        if b:
            budget_info = {"cost_center": cost_center, "available": s(budget.available(b)),
                           "within_budget": total <= budget.available(b)}
        else:
            budget_info = {"cost_center": cost_center, "available": None, "within_budget": False}

    facts = {"items": [{"requested": r["requirement"],
                        "best_option": ({k: r["options"][0][k] for k in
                                         ("name", "unit_price", "quantity", "line_total", "expected_delivery", "warnings")}
                                        if r["options"] else "no matching contract product")} for r in results],
             "estimated_total_incl_gst": s(total), "budget": budget_info}
    try:
        explanation, ai_explained = llm.chat_json([
            {"role": "system", "content": EXPLAIN_PROMPT},
            {"role": "user", "content": guardrails.wrap("observations", json.dumps(facts))},
        ], Explanation, company_id=company_id, module="buying", operation="explain").explanation, True
    except llm.LLMUnavailable:
        explanation, ai_explained = _template_explanation(facts), False

    return {"status": "RECOMMENDATIONS", "requirements": req.model_dump(mode="json"), "items": results,
            "estimated_total": s(total), "budget": budget_info, "explanation": explanation,
            "ai_explained": ai_explained}


def _template_explanation(facts: dict) -> str:
    parts = []
    for it in facts["items"]:
        b = it["best_option"]
        if isinstance(b, str):
            parts.append(f"No contract product matches '{it['requested']['product_type']}'.")
        else:
            parts.append(f"{b['quantity']} x {b['name']} at {b['unit_price']} each, total {b['line_total']} incl. GST"
                         + (f" ({'; '.join(b['warnings'])})" if b["warnings"] else "") + ".")
    parts.append(f"Estimated total: {facts['estimated_total_incl_gst']}.")
    if facts["budget"]:
        parts.append("Within budget." if facts["budget"]["within_budget"] else "Exceeds the available budget.")
    return " ".join(parts)
