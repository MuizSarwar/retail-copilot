"""Document dependencies — dependency injection for the document module.

Provides the document service as a FastAPI dependency.
"""

from fastapi import Depends

from app.core.database import AsyncSession, get_db
from app.modules.documents.repositories.document_repository import DocumentRepository
from app.modules.documents.services.document_service import DocumentService
from app.integrations.embeddings.client import EmbeddingClient


def get_document_repository(db: AsyncSession = Depends(get_db)) -> DocumentRepository:
    """Create a DocumentRepository with an active database session."""
    return DocumentRepository(session=db)


def get_embedding_client() -> EmbeddingClient:
    """Create an embedding client instance."""
    return EmbeddingClient()


def get_document_service(
    repository: DocumentRepository = Depends(get_document_repository),
    embedding_client: EmbeddingClient = Depends(get_embedding_client),
) -> DocumentService:
    """Create a DocumentService with the given repository and embedding client."""
    return DocumentService(repository=repository, embedding_client=embedding_client)