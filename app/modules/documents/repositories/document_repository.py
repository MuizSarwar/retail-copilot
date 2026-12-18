"""Document repository — database queries for documents and chunks.

All SQLAlchemy queries related to documents and chunks live here.
Controllers and services never contain raw database queries.
"""

from typing import List, Optional

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.models.chunk import KnowledgeChunk
from app.modules.documents.models.document import KnowledgeDocument


class DocumentRepository:
    """Repository for document-related database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_document(
        self,
        filename: str,
        storage_path: str,
        title: str,
        uploaded_by: int,
        file_size: int,
        content_type: str,
        content_hash: str,
        status: str = "pending",
    ) -> KnowledgeDocument:
        """Create a new document record."""
        document = KnowledgeDocument(
            filename=filename,
            storage_path=storage_path,
            title=title,
            uploaded_by=uploaded_by,
            file_size=file_size,
            content_type=content_type,
            content_hash=content_hash,
            status=status,
        )
        self.session.add(document)
        await self.session.flush()
        await self.session.refresh(document)
        return document

    async def get_document_by_id(self, document_id: int) -> Optional[KnowledgeDocument]:
        """Find a document by ID."""
        result = await self.session.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
        )
        return result.scalar_one_or_none()

    async def get_document_by_hash(self, content_hash: str) -> Optional[KnowledgeDocument]:
        """Find a document by content hash (for duplicate detection)."""
        result = await self.session.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.content_hash == content_hash)
        )
        return result.scalar_one_or_none()

    async def get_documents(
        self,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[List[KnowledgeDocument], int]:
        """Get paginated list of documents."""
        query = select(KnowledgeDocument).order_by(KnowledgeDocument.uploaded_at.desc())

        # Count total
        count_result = await self.session.execute(
            select(sa.func.count()).select_from(query.subquery())
        )
        total = count_result.scalar_one()

        # Apply pagination
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await self.session.execute(query)
        documents = result.scalars().all()

        return documents, total

    async def get_chunks_by_document(
        self, document_id: int
    ) -> List[KnowledgeChunk]:
        """Get all chunks for a document, ordered by chunk_index."""
        result = await self.session.execute(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == document_id)
            .order_by(KnowledgeChunk.chunk_index)
        )
        return list(result.scalars().all())

    async def delete_document(self, document_id: int) -> bool:
        """Delete a document and all its chunks (cascade delete).

        Returns True if the document was deleted, False if not found.
        """
        result = await self.session.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
        )
        document = result.scalar_one_or_none()
        if document is None:
            return False
        await self.session.delete(document)
        await self.session.flush()
        return True

    async def update_document_status(
        self,
        document_id: int,
        status: str,
    ) -> Optional[KnowledgeDocument]:
        """Update the status of a document."""
        document = await self.get_document_by_id(document_id)
        if document is None:
            return None
        document.status = status
        await self.session.flush()
        await self.session.refresh(document)
        return document

    async def create_chunk(
        self,
        document_id: int,
        chunk_index: int,
        content: str,
        embedding: list[float],
        chunk_metadata: dict = None,
    ) -> KnowledgeChunk:
        """Create a chunk for a document."""
        chunk = KnowledgeChunk(
            document_id=document_id,
            chunk_index=chunk_index,
            content=content,
            embedding=embedding,
            chunk_metadata=chunk_metadata,
        )
        self.session.add(chunk)
        await self.session.flush()
        await self.session.refresh(chunk)
        return chunk