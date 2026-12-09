from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from routes.dependencies import get_current_customer_id
from schemas.customer import Customer
from schemas.loan import (EmiInstallment, EmiStatus, LoanSummary, OverdueEmi,
                          PaymentRequest, PaymentResult)
from services import agreement_service, loan_service

router = APIRouter(tags=["Customer & Loans"])


@router.get("/me", response_model=Customer)
def my_profile(customer_id: int = Depends(get_current_customer_id)):
    try:
        return loan_service.get_customer(customer_id)
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/loans", response_model=list[LoanSummary])
def my_loans(customer_id: int = Depends(get_current_customer_id)):
    return loan_service.list_loans(customer_id)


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
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/loans/{loan_number}/agreement", response_class=FileResponse)
def download_agreement(loan_number: str, customer_id: int = Depends(get_current_customer_id)):
    try:
        loan_service.get_loan(customer_id, loan_number)  # 404 if not this customer's loan
    except loan_service.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    path = agreement_service.get_agreement_path(loan_number)
    return FileResponse(path, media_type="application/pdf", filename=f"{loan_number}.pdf")
