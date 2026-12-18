"""LLM integration client.

Defines an abstract interface for LLM providers and a concrete Groq
implementation. All LLM calls from the rest of the app go through this
interface.
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Optional


class LLMClient(ABC):
    """Abstract interface for LLM providers."""

    @abstractmethod
    async def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1000,
    ) -> str:
        """Send a chat completion request and return the assistant's response text.

        Args:
            messages: List of message dicts with "role" and "content" keys.
            model: Model name to use (overrides default if provided).
            temperature: Sampling temperature (0.0 to 2.0).
            max_tokens: Maximum tokens in the response.

        Returns:
            The assistant's response text.

        Raises:
            LLMError: If the provider returns an error.
        """
        ...


class GroqClient(LLMClient):
    """Groq API client using OpenAI-compatible chat completions endpoint."""

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-20b",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout: float = 30.0,
    ):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1000,
    ) -> str:
        import httpx

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, headers=headers, json=payload)

        if response.status_code == 429:
            raise LLMError("LLM rate limit exceeded. Please try again later.", status_code=429)
        if response.status_code >= 500:
            raise LLMError("LLM service temporarily unavailable.", status_code=503)
        if response.status_code >= 400:
            raise LLMError("LLM request failed.", status_code=400)
        if response.status_code != 200:
            raise LLMError(
                f"LLM request failed with status {response.status_code}.",
                status_code=response.status_code,
            )

        data = response.json()
        return data["choices"][0]["message"]["content"]


class LLMError(Exception):
    """Raised when the LLM provider returns an error."""

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(message)