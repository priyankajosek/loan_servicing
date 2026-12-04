"""Login logic: OTP check and JWT create/verify. No FastAPI code here."""

import os
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv

from database import get_connection

load_dotenv()

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_MINUTES = 60
FIXED_OTP = "1234"  # demo only - a real app would send a random OTP by SMS


class AuthError(Exception):
    pass


def find_customer_by_phone(phone):
    conn = get_connection()
    row = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
    conn.close()
    return dict(row) if row else None


def send_otp(phone):
    """Pretend to send an OTP. Fails if the phone is not a registered customer."""
    if not find_customer_by_phone(phone):
        raise AuthError("No customer registered with this phone number")
    return "OTP sent to your registered mobile number"


def verify_otp_and_create_token(phone, otp):
    customer = find_customer_by_phone(phone)
    if not customer:
        raise AuthError("No customer registered with this phone number")
    if otp != FIXED_OTP:
        raise AuthError("Invalid OTP")

    payload = {
        "sub": str(customer["id"]),
        "name": customer["name"],
        "exp": datetime.now(timezone.utc) + timedelta(minutes=TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token):
    """Return the customer id stored in the token, or raise AuthError."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise AuthError("Token expired, please log in again")
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise AuthError("Invalid token")
