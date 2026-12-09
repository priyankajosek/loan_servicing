"""Shared FastAPI dependency: read the JWT from the Authorization header."""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.auth_service import AuthError, decode_token

# HTTPBearer reads the "Authorization: Bearer <token>" header.
# If the header is missing it rejects the request with 401 by itself.
# It also adds the "Authorize" button on the /docs page.
bearer = HTTPBearer()


def get_current_customer_id(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> int:
    """Used by protected endpoints as `customer_id: int = Depends(get_current_customer_id)`.

    FastAPI runs this before the endpoint. If the token is valid, the endpoint gets the
    logged-in customer's id; if not, the request stops here with a 401 error.
    The customer id always comes from the token - never from the URL or request body -
    so a customer cannot pretend to be someone else."""
    try:
        return decode_token(creds.credentials)   # creds.credentials = the token text
    except AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
