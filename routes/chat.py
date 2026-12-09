import logging

from fastapi import APIRouter, Depends, HTTPException

from routes.dependencies import get_current_customer_id
from schemas.auth import MessageResponse
from schemas.chat import ChatRequest, ChatResponse
from services import chat_service

router = APIRouter(prefix="/chat", tags=["Chatbot"])
log = logging.getLogger(__name__)


@router.post("", response_model=ChatResponse)
def chat(body: ChatRequest, customer_id: int = Depends(get_current_customer_id)):
    try:
        return ChatResponse(reply=chat_service.chat(customer_id, body.message))
    except Exception:
        log.exception("Chatbot failed")
        raise HTTPException(status_code=503, detail="The assistant is unavailable right now. "
                                                    "Please try again later.")


@router.post("/reset", response_model=MessageResponse)
def reset(customer_id: int = Depends(get_current_customer_id)):
    chat_service.reset_chat(customer_id)
    return MessageResponse(message="Conversation cleared")
