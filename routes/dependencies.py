"""Shared FastAPI dependency: read the JWT from the Authorization header."""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.auth_service import AuthError, decode_token

bearer = HTTPBearer()


def get_current_customer_id(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> int:
    try:
        return decode_token(creds.credentials)
    except AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
