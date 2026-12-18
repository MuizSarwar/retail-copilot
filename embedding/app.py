"""Embedding service - provides text embedding via HTTP API.

Uses sentence-transformers/all-MiniLM-L6-v2 to produce 384-dimensional
embeddings. Runs as a Docker container in the retail-copilot stack.
"""

import asyncio
from typing import List

import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

app = FastAPI(title="Embedding Service", version="1.0.0")

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384

model: SentenceTransformer | None = None


class EmbedRequest(BaseModel):
    """Request to embed one or more texts."""
    texts: List[str]


class EmbedResponse(BaseModel):
    """Response containing embeddings."""
    embeddings: List[List[float]]
    dimension: int


@app.on_event("startup")
async def load_model():
    """Load the embedding model on startup."""
    global model
    model = SentenceTransformer(MODEL_NAME)


@app.get("/health")
async def health():
    """Health check endpoint."""
    if model is None:
        return {"status": "initializing"}
    return {"status": "ok", "model": MODEL_NAME, "dimension": EMBEDDING_DIMENSION}


@app.post("/embed", response_model=EmbedResponse)
async def embed(request: EmbedRequest):
    """Embed one or more text strings into vectors."""
    if model is None:
        raise HTTPException(status_code=503, detail="Embedding model not loaded yet")

    if not request.texts:
        raise HTTPException(status_code=400, detail="No texts provided")

    embeddings = model.encode(request.texts, convert_to_numpy=True)

    # Validate dimension
    if embeddings.shape[1] != EMBEDDING_DIMENSION:
        raise HTTPException(
            status_code=500,
            detail=f"Unexpected embedding dimension: {embeddings.shape[1]}, expected {EMBEDDING_DIMENSION}",
        )

    return EmbedResponse(
        embeddings=embeddings.tolist(),
        dimension=EMBEDDING_DIMENSION,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)