"""Embedding service client.

Calls the local Docker embedding service to generate embeddings for text.
The embedding service runs sentence-transformers/all-MiniLM-L6-v2 and
produces 384-dimensional vectors.

All embedding calls from the rest of the app go through this module.
"""

from typing import List

import httpx

from app.core.config import settings


class EmbeddingClient:
    """Client for the local embedding service.

    Sends text to the embedding service and receives 384-dimensional
    embeddings in return.
    """

    def __init__(
        self,
        base_url: str = None,
        dimension: int = None,
        timeout: float = 30.0,
    ):
        self.base_url = base_url or settings.embedding_service_url
        self.dimension = dimension or settings.embedding_dimension
        self.timeout = timeout

    async def embed_text(self, text: str) -> List[float]:
        """Embed a single text string.

        Args:
            text: The text to embed.

        Returns:
            A list of floats representing the embedding vector.

        Raises:
            EmbeddingError: If the embedding service returns an error.
        """
        results = await self.embed_texts([text])
        return results[0]

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple text strings.

        Args:
            texts: List of text strings to embed.

        Returns:
            A list of embedding vectors, each a list of floats.

        Raises:
            EmbeddingError: If the embedding service returns an error.
        """
        if not texts:
            return []

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.post(
                    f"{self.base_url}/embed",
                    json={"texts": texts},
                )
            except httpx.ConnectError as e:
                raise EmbeddingError(f"Embedding service connection failed: {e}")
            except httpx.TimeoutException as e:
                raise EmbeddingError(f"Embedding service timeout: {e}")
            except httpx.RequestError as e:
                raise EmbeddingError(f"Embedding service request error: {e}")

        if response.status_code >= 500:
            raise EmbeddingError("Embedding service temporarily unavailable.", status_code=503)
        if response.status_code >= 400:
            raise EmbeddingError("Embedding request failed.", status_code=response.status_code)
        if response.status_code != 200:
            raise EmbeddingError(
                f"Embedding request failed with status {response.status_code}.",
                status_code=response.status_code,
            )

        data = response.json()
        embeddings = data.get("embeddings", [])
        dimension = data.get("dimension", 0)

        if dimension != self.dimension:
            raise EmbeddingError(
                f"Embedding dimension mismatch: expected {self.dimension}, got {dimension}",
            )

        if len(embeddings) != len(texts):
            raise EmbeddingError(
                f"Embedding count mismatch: expected {len(texts)}, got {len(embeddings)}",
            )

        return embeddings


class EmbeddingError(Exception):
    """Raised when the embedding service returns an error."""

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(message)