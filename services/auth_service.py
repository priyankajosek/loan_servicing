"""Login logic: OTP check and JWT create/verify. No FastAPI code here."""

import os
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv

from database import get_connection

load_dotenv()   # reads .env into environment variables, so os.getenv can see them

# The secret is used to sign tokens. Anyone who knows it can create valid tokens for
# any customer, so it must stay private (it lives in .env, which is not committed).
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"   # HMAC-SHA256: the same secret signs and verifies the token
TOKEN_EXPIRE_MINUTES = 60
FIXED_OTP = "1234"  # demo only - a real app would send a random OTP by SMS


class AuthError(Exception):
    """Raised for any login problem. Routes turn it into a 401/404 HTTP error."""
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

    # A JWT is just this data + a signature. Anyone can READ the payload (it's only
    # base64-encoded, not encrypted), so never put secrets in it. But nobody can CHANGE
    # it without the secret - changing "sub" would break the signature.
    payload = {
        "sub": str(customer["id"]),   # "subject" = who the token is for (must be a string)
        "name": customer["name"],
        "exp": datetime.now(timezone.utc) + timedelta(minutes=TOKEN_EXPIRE_MINUTES),  # expiry
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token):
    """Return the customer id stored in the token, or raise AuthError."""
    try:
        # decode() checks the signature AND the expiry time; it raises if either is wrong
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise AuthError("Token expired, please log in again")
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise AuthError("Invalid token")
