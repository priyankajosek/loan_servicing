"""
Customer and loan endpoints. All of them need a login token.

Every endpoint gets `customer_id` from the token (via get_current_customer_id) and
passes it to the service, so a customer can only ever see or pay their own loans.
Asking for someone else's loan returns 404 "not found" - we don't even reveal
that the loan exists.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from routes.dependencies import get_current_customer_id
from schemas.customer import Customer
from schemas.loan import (EmiInstallment, EmiStatus, LoanSummary, OverdueEmi,
                          PaymentRequest, PaymentResult)
from services import agreement_service, loan_service

router = APIRouter(tags=["Customer & Loans"])

# response_model=... tells FastAPI the shape of the response: it validates the data,
# drops any extra fields, and shows the exact format on the /docs page.


@router.get("/me", response_model=Customer)
def my_profile(customer_id: int = Depends(get_current_customer_id)):
    try:
        return loan_service.get_customer(customer_id)
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/loans", response_model=list[LoanSummary])
def my_loans(customer_id: int = Depends(get_current_customer_id)):
    return loan_service.list_loans(customer_id)


# NOTE: this must be defined BEFORE "/loans/{loan_number}". FastAPI checks routes in
# order, and "/loans/{loan_number}" would otherwise treat the word "overdue" as a
# loan number and return "Loan overdue not found".
@router.get("/loans/overdue", response_model=list[OverdueEmi])
def my_overdues(customer_id: int = Depends(get_current_customer_id)):
    return loan_service.get_overdues(customer_id)


@router.get("/loans/{loan_number}", response_model=LoanSummary)
def loan_details(loan_number: str, customer_id: int = Depends(get_current_customer_id)):
    try:
        return loan_service.get_loan(customer_id, loan_number)
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/loans/{loan_number}/schedule", response_model=list[EmiInstallment])
def loan_schedule(
    loan_number: str,
    # Optional query parameter: /loans/PFL-BL-1003/schedule?status=OVERDUE
    # EmiStatus only allows PAID / DUE / OVERDUE - anything else gets a 422 error automatically
    status: Optional[EmiStatus] = None,
    customer_id: int = Depends(get_current_customer_id),
):
    try:
        return loan_service.get_schedule(customer_id, loan_number, status)
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/loans/{loan_number}/pay", response_model=PaymentResult)
def pay_emi(loan_number: str, body: PaymentRequest, customer_id: int = Depends(get_current_customer_id)):
    try:
        return loan_service.pay_next_emi(customer_id, loan_number, body.amount)
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except loan_service.PaymentError as e:
        raise HTTPException(status_code=400, detail=str(e))   # 400 = bad request (e.g. wrong amount)


@router.get("/loans/{loan_number}/agreement", response_class=FileResponse)
def download_agreement(loan_number: str, customer_id: int = Depends(get_current_customer_id)):
    # agreement_service doesn't check who is asking, so we must check ownership here first
    try:
        loan_service.get_loan(customer_id, loan_number)  # 404 if not this customer's loan
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    path = agreement_service.get_agreement_path(loan_number)   # creates the PDF if missing
    # filename=... makes the browser download it as "PFL-XX-1234.pdf"
    return FileResponse(path, media_type="application/pdf", filename=f"{loan_number}.pdf")
