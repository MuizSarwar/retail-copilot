"""Chat service — business logic for the AI chat endpoint.

Handles conversation flow, system prompt injection, LLM delegation,
and tool-calling loop. No HTTP concerns here — all HTTP handling lives
in the controller.
"""

import logging
from typing import List

from app.core.exceptions import AppError, Conflict
from app.integrations.llm.client import LLMClient, LLMError
from app.integrations.llm.tools import ToolRegistry
from app.modules.chat.schemas.chat import ChatMessage, ChatRequest, ChatResponse


MAX_MESSAGES = 20
MAX_TOTAL_CHARS = 4000
MAX_TOOL_ROUNDS = 3

logger = logging.getLogger("retail-copilot")


class ChatService:
    """Chat service that coordinates LLM calls with conversation history
    and tool calling."""

    def __init__(self, llm_client: LLMClient, tool_registry: ToolRegistry):
        self.llm_client = llm_client
        self.tool_registry = tool_registry

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Process a chat request and return the assistant's response.

        Validates input, constructs the message list with the system prompt,
        calls the LLM, and handles tool calling if the model requests tools.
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
        messages: List[dict] = [system_message]
        for msg in request.messages:
            messages.append({"role": msg.role, "content": msg.content})

        # Get tool definitions for the LLM
        tool_defs = self.tool_registry.list_tools()

        # Tool-calling loop (max MAX_TOOL_ROUNDS iterations)
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                response = await self.llm_client.chat_completion(
                    messages=messages,
                    tools=tool_defs,
                )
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

            # If the model returned a normal text response, we're done
            if response.get("type") == "text":
                return ChatResponse(message=response["content"], role="assistant")

            # The model requested tool calls
            tool_calls = response.get("tool_calls", [])

            # Add assistant's tool-call message to conversation
            messages.append(
                {
                    "role": "assistant",
                    "content": response.get("content", "") or "",
                    "tool_calls": tool_calls,
                }
            )

            # Execute each tool and add results
            for tool_call in tool_calls:
                tool_name = tool_call["name"]
                tool_args = tool_call["arguments"]

                # Parse arguments (they come as a JSON string from Groq)
                import json

                try:
                    parsed_args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
                except (json.JSONDecodeError, TypeError):
                    parsed_args = {}

                # Execute the tool
                tool_result = await self.tool_registry.execute(tool_name, parsed_args)

                # Check if the tool result indicates an error
                if isinstance(tool_result, dict) and "error" in tool_result:
                    raise AppError(
                        code="tool_error",
                        message=tool_result["error"],
                        status_code=503,
                    )

                # Add tool result back to conversation
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call["id"],
                        "content": str(tool_result),
                    }
                )

        # If we exit the loop without a text response, the model kept
        # requesting tools. Return a clear message.
        return ChatResponse(
            message="I wasn't able to complete your request after looking up information. "
            "Could you try rephrasing your question?",
            role="assistant",
        )