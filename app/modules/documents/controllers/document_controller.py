"""Document controller — HTTP layer for document endpoints.

Controllers only handle HTTP concerns: parse requests, call services,
return responses. No database queries, no business logic.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.core.database import AsyncSession, get_db
from app.modules.auth.dependencies.auth import get_current_user, require_admin
from app.modules.auth.models.user import User
from app.modules.documents.dependencies.document import get_document_service
from app.modules.documents.schemas.documents import (
    DocumentListResponse,
    DocumentResponse,
)
from app.modules.documents.services.document_service import DocumentService

router = APIRouter()


@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["documents"],
)
async def upload_document(
    file: UploadFile = File(...),
    service=Depends(get_document_service),
    _admin: User = Depends(require_admin()),
) -> DocumentResponse:
    """Upload a document for RAG processing.

    Admin-only. Accepts .txt, .md, .pdf files up to 10 MB.
    The document is automatically ingested: text is extracted, chunked,
    embedded, and stored in PostgreSQL with pgvector.
    """
    file_content = await file.read()
    document = await service.upload_document(
        file_content=file_content,
        filename=file.filename,
        uploaded_by=_admin.id,
        title=file.filename,
    )
    return DocumentResponse.model_validate(document)


@router.get(
    "",
    response_model=DocumentListResponse,
    tags=["documents"],
)
async def list_documents(
    page: int = 1,
    page_size: int = 20,
    service=Depends(get_document_service),
    _user: User = Depends(get_current_user),
) -> DocumentListResponse:
    """List uploaded documents.

    Accessible to both employees and admins.
    """
    return await service.get_documents(page=page, page_size=page_size)


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    tags=["documents"],
)
async def get_document(
    document_id: int,
    service: DocumentService = Depends(get_document_service),
    _user: User = Depends(get_current_user),
) -> DocumentResponse:
    """Get one document by ID.
    Accessible to both employees and admins.
    """
    doc = await service.get_document_by_id(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentResponse.model_validate(doc)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["documents"],
)
async def delete_document(
    document_id: int,
    service=Depends(get_document_service),
    _admin: User = Depends(require_admin()),
):
    """Delete a document, its chunks, and the stored file.

    Admin-only. Returns 204 on success, 404 if not found.
    """
    await service.delete_document(document_id)
    return None