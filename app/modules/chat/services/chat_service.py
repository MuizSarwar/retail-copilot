"""Chat service — business logic for the AI chat endpoint.

Handles conversation flow, system prompt injection, and delegation to the LLM client.
No HTTP concerns here — all HTTP handling lives in the controller.
"""

import logging
from typing import List

from app.core.exceptions import AppError, Conflict
from app.integrations.llm.client import LLMClient, LLMError
from app.modules.chat.schemas.chat import ChatMessage, ChatRequest, ChatResponse


MAX_MESSAGES = 20
MAX_TOTAL_CHARS = 4000

logger = logging.getLogger("retail-copilot")


class ChatService:
    """Chat service that coordinates LLM calls with conversation history."""

    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Process a chat request and return the assistant's response.

        Validates input, constructs the message list with the system prompt,
        calls the LLM, and returns the response.
        """
        # Validate: no empty messages
        for msg in request.messages:
            if not msg.content.strip():
                raise Conflict(message="Message content cannot be empty.")

        # Validate: only user and assistant roles allowed
        for msg in request.messages:
            if msg.role not in ("user", "assistant"):
                raise Conflict(
                    message=f"Invalid role '{msg.role}'. Only 'user' and 'assistant' are allowed."
                )

        # Limit: max 20 messages
        if len(request.messages) > MAX_MESSAGES:
            raise Conflict(
                message=f"Conversation too long. Maximum {MAX_MESSAGES} messages allowed."
            )

        # Limit: total character count
        total_chars = sum(len(msg.content) for msg in request.messages)
        if total_chars > MAX_TOTAL_CHARS:
            raise Conflict(
                message=f"Conversation too long. Maximum {MAX_TOTAL_CHARS} characters allowed."
            )

        # Load system prompt
        from app.integrations.llm.system_prompt import get_system_prompt

        system_message = {"role": "system", "content": get_system_prompt()}

        # Build message list: system prompt + conversation history
        # The new user message is already the last item in request.messages,
        # so we don't duplicate it.
        messages: List[dict] = [system_message]
        for msg in request.messages:
            messages.append({"role": msg.role, "content": msg.content})

        # Call the LLM
        try:
            response_text = await self.llm_client.chat_completion(messages=messages)
        except LLMError as e:
            raise AppError(
                code="llm_error",
                message=e.message,
                status_code=e.status_code if e.status_code >= 500 else 503,
            )
        except Exception as e:
            logger.error(f"LLM error: {e}")
            raise AppError(
                code="llm_error",
                message="The AI service is temporarily unavailable. Please try again later.",
                status_code=503,
            )

        return ChatResponse(message=response_text, role="assistant")