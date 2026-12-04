from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

LoanStatus = Literal["ACTIVE", "CLOSED"]
EmiStatus = Literal["PAID", "DUE", "OVERDUE"]


class LoanSummary(BaseModel):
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
    amount: float = Field(gt=0)


class PaymentResult(BaseModel):
    message: str
    paid_on: date
    loan: LoanSummary
