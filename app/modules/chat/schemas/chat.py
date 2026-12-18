"""Pydantic schemas for the AI chat endpoint.

Defines request and response bodies for the /api/v1/chat endpoint.
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    """A single message in a conversation."""

    role: Literal["user", "assistant"] = Field(
        ..., description="Message role: 'user' or 'assistant'"
    )
    content: str = Field(..., min_length=1, description="Message content")


class ChatRequest(BaseModel):
    """Request schema for the chat endpoint."""

    messages: List[ChatMessage] = Field(
        ..., min_length=1, description="Conversation history including the new user message"
    )


class ChatResponse(BaseModel):
    """Response schema for the chat endpoint."""

    message: str = Field(..., description="The assistant's reply")
    role: Literal["assistant"] = Field("assistant", description="Message role, always 'assistant'")