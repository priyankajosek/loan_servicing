"""Chatbot endpoints. Like the loan endpoints, they need a login token."""
import logging

from fastapi import APIRouter, Depends, HTTPException

from routes.dependencies import get_current_customer_id
from schemas.auth import MessageResponse
from schemas.chat import ChatRequest, ChatResponse
from services import chat_service

router = APIRouter(prefix="/chat", tags=["Chatbot"])
log = logging.getLogger(__name__)


# This is a normal `def` (not `async def`) on purpose: the agent call is slow and
# blocking (it waits for Gemini). FastAPI runs `def` endpoints in a separate thread,
# so one customer's chat doesn't freeze the server for everyone else.
@router.post("", response_model=ChatResponse)   # "" = the prefix itself, i.e. POST /chat
def chat(body: ChatRequest, customer_id: int = Depends(get_current_customer_id)):
    try:
        return ChatResponse(reply=chat_service.chat(customer_id, body.message))
    except Exception:
        # Anything can fail here: missing API key, Gemini down, rate limit, network...
        # Log the full error for us (in the server console), but show the customer a
        # friendly message without technical details. 503 = service unavailable.
        log.exception("Chatbot failed")
        raise HTTPException(status_code=503, detail="The assistant is unavailable right now. "
                                                    "Please try again later.")


@router.post("/reset", response_model=MessageResponse)
def reset(customer_id: int = Depends(get_current_customer_id)):
    """Forget this customer's conversation history and start a new chat."""
    chat_service.reset_chat(customer_id)
    return MessageResponse(message="Conversation cleared")
