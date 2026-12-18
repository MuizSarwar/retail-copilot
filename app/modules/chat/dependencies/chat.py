"""Chat dependencies — dependency injection for the chat module.

Provides the LLM client and chat service as FastAPI dependencies.
"""

from fastapi import Depends

from app.core.config import settings
from app.integrations.llm.client import GroqClient, LLMClient
from app.modules.chat.services.chat_service import ChatService


def get_llm_client() -> LLMClient:
    """Create and return an LLM client instance.

    Currently uses Groq. In tests, this dependency can be overridden
    with a mock/fake client.
    """
    return GroqClient(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        base_url=settings.groq_base_url,
    )


def get_chat_service(
    llm_client: LLMClient = Depends(get_llm_client),
) -> ChatService:
    """Create a ChatService with the given LLM client."""
    return ChatService(llm_client=llm_client)