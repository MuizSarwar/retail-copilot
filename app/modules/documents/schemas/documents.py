"""Pydantic schemas for document management.

Defines request and response bodies for document endpoints:
- Upload: POST /api/v1/documents/upload
- List: GET /api/v1/documents
- Delete: DELETE /api/v1/documents/{id}
"""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class DocumentUploadResponse(BaseModel):
    """Response schema for document upload."""

    id: int
    filename: str
    title: Optional[str]
    storage_path: str
    file_size: Optional[int]
    content_type: Optional[str]
    status: str
    uploaded_at: datetime


class DocumentResponse(BaseModel):
    """Response schema for a document."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    storage_path: str
    title: Optional[str]
    uploaded_by: int
    uploaded_at: datetime
    file_size: Optional[int]
    content_type: Optional[str]
    status: str
    content_hash: Optional[str]


class DocumentListResponse(BaseModel):
    """Paginated list of documents."""

    items: List[DocumentResponse]
    total: int
    page: int
    page_size: int


class ChunkResponse(BaseModel):
    """Response schema for a document chunk."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    chunk_index: int
    content: str
    embedding: Optional[List[float]]
    embedding_dimension: int
    chunk_metadata: Optional[dict]
    created_at: datetime