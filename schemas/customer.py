from typing import Optional

from pydantic import BaseModel


class Customer(BaseModel):
    id: int
    name: str
    phone: str
    email: Optional[str] = None
    pan: str
    city: Optional[str] = None
