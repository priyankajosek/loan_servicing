"""
Login endpoints. The login flow is:
    1. POST /auth/send-otp    {"phone": "..."}                -> "OTP sent"
    2. POST /auth/verify-otp  {"phone": "...", "otp": "1234"} -> {"access_token": "..."}
    3. Send the token on every other request: Authorization: Bearer <access_token>
"""
from fastapi import APIRouter, HTTPException

from schemas.auth import MessageResponse, SendOtpRequest, TokenResponse, VerifyOtpRequest
from services import auth_service

# prefix="/auth" is added in front of every path below; tags group them on the /docs page
router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/send-otp", response_model=MessageResponse)
def send_otp(body: SendOtpRequest):
    # The service raises its own AuthError (it knows nothing about HTTP);
    # the route turns that into the right HTTP status code.
    try:
        return MessageResponse(message=auth_service.send_otp(body.phone))
    except auth_service.AuthError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/verify-otp", response_model=TokenResponse)
def verify_otp(body: VerifyOtpRequest):
    try:
        token = auth_service.verify_otp_and_create_token(body.phone, body.otp)
    except auth_service.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return TokenResponse(access_token=token)
