"""Chat controller — HTTP layer for the AI chat endpoint.

Controllers only handle HTTP concerns: parse requests, call services,
return responses. No business logic or database queries here.
"""

from fastapi import APIRouter, Depends, status

from app.modules.auth.dependencies.auth import get_current_user
from app.modules.auth.models.user import User
from app.modules.chat.dependencies.chat import get_chat_service
from app.modules.chat.schemas.chat import ChatRequest, ChatResponse
from app.modules.chat.services.chat_service import ChatService

router = APIRouter()


@router.post(
    "",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
    tags=["chat"],
)
async def chat(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
    _user: User = Depends(get_current_user),
) -> ChatResponse:
    """Chat with the AI assistant.

    Accepts a new user message and previous conversation history.
    Returns the assistant's response.

    Accessible to both employees and admins.
    """
    return await service.chat(request)