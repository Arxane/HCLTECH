"""Pydantic request models: every API input is validated here before it
reaches business code (input validation)."""
import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

Role = Literal["buyer", "approver", "finance", "procurement_manager", "admin"]
Money = Decimal


def _email(v: str) -> str:
    v = v.strip().lower()
    if not EMAIL_RE.match(v):
        raise ValueError("invalid email")
    return v


Email = Annotated[str, AfterValidator(_email)]


# ---------- Auth & users ----------
class CompanyRegistration(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    gstin: str
    pan: str
    admin_name: str = Field(min_length=2, max_length=100)
    admin_email: Email
    admin_password: str = Field(min_length=8, max_length=128)

    @field_validator("gstin", "pan")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def check_tax_ids(self):
        if not PAN_RE.match(self.pan):
            raise ValueError("PAN must look like AAAAA9999A")
        if not GSTIN_RE.match(self.gstin):
            raise ValueError("GSTIN must be 15 characters, e.g. 27AABCM1234A1Z5")
        if self.gstin[2:12] != self.pan:
            raise ValueError("GSTIN characters 3-12 must equal the PAN")
        return self


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: Email
    password: str = Field(min_length=8, max_length=128)
    role: Role


class UserUpdate(BaseModel):
    role: Role | None = None
    is_active: bool | None = None


# ---------- Catalogue, cart, budgets, matrix ----------
class PriceTier(BaseModel):
    min_qty: int = Field(ge=1)
    unit_price: Money = Field(gt=0, max_digits=12, decimal_places=2)


class PriceTiersUpdate(BaseModel):
    tiers: list[PriceTier] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def needs_base(self):
        if not any(t.min_qty == 1 for t in self.tiers):
            raise ValueError("a base tier with min_qty = 1 is required")
        return self


class CartItemSet(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=100000)


class BudgetSet(BaseModel):
    cost_center: str = Field(min_length=2, max_length=50)
    amount: Money = Field(ge=0, max_digits=14, decimal_places=2)


class MatrixLevel(BaseModel):
    level: int = Field(ge=1, le=10)
    role: Literal["approver", "finance", "procurement_manager", "admin"]
    min_amount: Money = Field(ge=0, max_digits=14, decimal_places=2)


class MatrixUpdate(BaseModel):
    levels: list[MatrixLevel] = Field(min_length=1, max_length=10)


class InventorySet(BaseModel):
    on_hand: int = Field(ge=0)
    reorder_level: int = Field(ge=0)
    reorder_qty: int = Field(ge=0)
    cost_center: str = Field(min_length=2, max_length=50)


# ---------- Requisitions & approvals ----------
class RequisitionCreate(BaseModel):
    cost_center: str = Field(min_length=2, max_length=50)
    delivery_location: str = Field(min_length=2, max_length=200)
    required_date: date
    justification: str = Field(min_length=5, max_length=1000)

    @field_validator("required_date")
    @classmethod
    def not_past(cls, v: date) -> date:
        if v < date.today():
            raise ValueError("required date cannot be in the past")
        return v


class ApprovalDecision(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    comment: str = Field(default="", max_length=500)


# ---------- GRN, invoices ----------
class GRNLine(BaseModel):
    po_line_id: int
    received_qty: int = Field(ge=0)
    damaged_qty: int = Field(ge=0)

    @model_validator(mode="after")
    def damaged_le_received(self):
        if self.damaged_qty > self.received_qty:
            raise ValueError("damaged quantity cannot exceed received quantity")
        return self


class GRNCreate(BaseModel):
    lines: list[GRNLine] = Field(min_length=1)
    notes: str = Field(default="", max_length=500)


class InvoiceLine(BaseModel):
    po_line_id: int
    quantity: int = Field(ge=0)
    unit_price: Money = Field(ge=0, max_digits=12, decimal_places=2)


class InvoiceCreate(BaseModel):
    po_id: int
    supplier_invoice_no: str = Field(min_length=1, max_length=50)
    invoice_date: date
    lines: list[InvoiceLine] = Field(min_length=1)


# ---------- AI ----------
class BuyingRequest(BaseModel):
    message: str = Field(min_length=3, max_length=2000)
    cost_center: str | None = Field(default=None, max_length=50)


class RagQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class AgentRunRequest(BaseModel):
    goal: str | None = Field(default=None, max_length=500)


class ProposalDecision(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
