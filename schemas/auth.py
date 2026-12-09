from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

# Reusable field types. Invalid values are rejected by FastAPI with a 422 error
# before our code runs, so the services never see a badly formatted phone or OTP.

# Indian mobile number: exactly 10 digits, starting with 6, 7, 8 or 9.
# strip_whitespace removes accidental spaces at the start or end, e.g. " 9876543210 ".
Phone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[6-9]\d{9}$"),
    Field(description="10-digit Indian mobile number", examples=["9876543210"]),
]

# OTP: exactly 4 digits
Otp = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^\d{4}$"),
    Field(description="4-digit OTP", examples=["1234"]),
]


class SendOtpRequest(BaseModel):
    phone: Phone


class VerifyOtpRequest(BaseModel):
    phone: Phone
    otp: Otp


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
