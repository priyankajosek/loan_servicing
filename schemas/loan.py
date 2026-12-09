from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

# Literal = only these exact values are allowed. Anything else fails validation, both
# for data coming in (e.g. ?status=FOO -> 422 error) and data read from the database.
LoanStatus = Literal["ACTIVE", "CLOSED"]
EmiStatus = Literal["PAID", "DUE", "OVERDUE"]

# Fields typed as `date` accept SQLite's "2025-08-15" text and convert it to a real
# Python date automatically. In JSON responses they're turned back into "2025-08-15".


class LoanSummary(BaseModel):
    """A loan from the loans table + figures calculated from its EMI schedule."""
    loan_number: str
    customer_id: int
    loan_type: str
    principal: float
    interest_rate: float          # annual %, reducing balance
    tenure_months: int
    emi_amount: float
    disbursed_on: date
    status: LoanStatus
    emis_paid: int
    emis_overdue: int
    emis_remaining: int
    overdue_amount: float
    outstanding_principal: float
    next_due_date: Optional[date] = None   # None when the loan is fully paid


class EmiInstallment(BaseModel):
    installment_no: int
    due_date: date
    emi_amount: float
    principal_part: float
    interest_part: float
    balance_after: float
    status: EmiStatus
    paid_on: Optional[date] = None


class OverdueEmi(BaseModel):
    loan_number: str
    installment_no: int
    due_date: date
    emi_amount: float
    days_past_due: int


class PaymentRequest(BaseModel):
    amount: float = Field(gt=0)   # gt=0: must be greater than 0, otherwise a 422 error


class PaymentResult(BaseModel):
    message: str
    paid_on: date
    loan: LoanSummary
