"""Document service — business logic for document management and RAG ingestion.

Handles:
- File upload and secure storage
- Text extraction from .txt, .md, .pdf files
- Text chunking with overlap
- Embedding generation via embedding service
- Document and chunk storage in PostgreSQL
- Document listing and deletion

All database access goes through the repository layer.
All embedding calls go through the embedding client.
"""

import hashlib
import os
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from app.core.config import settings
from app.core.exceptions import Conflict, NotFound
from app.modules.documents.models.document import KnowledgeDocument, KnowledgeChunk
from app.modules.documents.repositories.document_repository import DocumentRepository
from app.modules.documents.schemas.documents import (
    DocumentResponse,
    DocumentListResponse,
)
from app.integrations.embeddings.client import EmbeddingClient

# Allowed file extensions for document upload
ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf"}

# Maximum file size: 10 MB
MAX_FILE_SIZE = 10 * 1024 * 1024

# Upload directory (should be a persistent Docker volume)
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "/app/uploads"))


def _safe_filename(filename: str) -> str:
    """Generate a safe filename for storage.

    Removes path components and dangerous characters to prevent
    directory traversal attacks.
    """
    # Remove any directory components
    base = Path(filename).name
    # Replace dangerous characters
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in base)
    # Prepend UUID to avoid collisions
    return f"{uuid.uuid4().hex}_{safe}"


def _extract_text(file_path: Path, content_type: str) -> str:
    """Extract plain text from an uploaded file.

    Supports .txt, .md, and .pdf files.
    """
    suffix = file_path.suffix.lower()

    if suffix == ".txt" or suffix == ".md":
        return file_path.read_text(encoding="utf-8")

    if suffix == ".pdf":
        return _extract_pdf_text(file_path)

    raise ValueError(f"Unsupported file type: {suffix}")


def _extract_pdf_text(file_path: Path) -> str:
    """Extract text from a PDF file."""
    try:
        import pypdf
    except ImportError:
        raise ValueError("PDF extraction library not available")

    reader = pypdf.PdfReader(str(file_path))
    text_parts = []
    for page in reader.pages:
        try:
            text = page.extract_text()
            if text:
                text_parts.append(text)
        except Exception:
            # Skip pages that can't be extracted
            continue

    return "\n".join(text_parts)


def _chunk_text(
    text: str,
    chunk_size: int = 150,
    overlap: int = 40,
) -> List[str]:
    """Split text into overlapping chunks.

    Splits at sentence boundaries when possible to preserve meaning.
    Returns chunks of approximately chunk_size words with overlap words
    of overlap between consecutive chunks.

    Args:
        text: The text to chunk.
        chunk_size: Target number of words per chunk.
        overlap: Number of words to overlap between chunks.

    Returns:
        List of chunk text strings.
    """
    if not text.strip():
        return []

    # Split into sentences (simple heuristic)
    import re

    # Split on sentence-ending punctuation followed by whitespace
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())

    chunks = []
    current_chunk = []
    current_length = 0

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue

        sentence_words = len(sentence.split())

        # If this sentence alone exceeds chunk_size, split it further
        if sentence_words > chunk_size:
            # First, save any accumulated chunk
            if current_chunk:
                chunks.append(" ".join(current_chunk))
                current_chunk = []
                current_length = 0

            # Split the long sentence into words
            words = sentence.split()
            for i in range(0, len(words), chunk_size - overlap):
                chunk_words = words[i : i + chunk_size]
                chunks.append(" ".join(chunk_words))
            continue

        # Check if adding this sentence would exceed chunk_size
        if current_length + sentence_words > chunk_size and current_chunk:
            chunks.append(" ".join(current_chunk))
            # Start new chunk with overlap
            overlap_words = current_chunk[-overlap:] if len(current_chunk) >= overlap else current_chunk
            current_chunk = overlap_words + [sentence]
            current_length = sum(len(w.split()) for w in current_chunk)
        else:
            current_chunk.append(sentence)
            current_length += sentence_words

    # Add remaining chunk
    if current_chunk:
        chunks.append(" ".join(current_chunk))

    return chunks


class DocumentService:
    """Document service — business logic for document management and RAG ingestion.

    Handles file upload, text extraction, chunking, embedding, and storage.
    All database access goes through the repository layer.
    All embedding calls go through the embedding client.
    """

    def __init__(
        self,
        repository: DocumentRepository,
        embedding_client: EmbeddingClient,
    ):
        self.repository = repository
        self.embedding_client = embedding_client

    async def upload_document(
        self,
        file_content: bytes,
        filename: str,
        uploaded_by: int,
        title: Optional[str] = None,
    ) -> DocumentResponse:
        """Upload and ingest a document.

        Full workflow:
        1. Validate file (extension, size, content)
        2. Save file to storage
        3. Create document record
        4. Extract text from file
        5. Chunk text
        6. Generate embeddings for chunks
        7. Store chunks in database
        8. Update document status

        All steps run in a single database transaction.
        """
        # Validate file extension
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise Conflict(
                message=f"Unsupported file type: {suffix}. Allowed: {', '.join(ALLOWED_EXTENSIONS)}"
            )

        # Validate file size
        if len(file_content) > MAX_FILE_SIZE:
            raise Conflict(
                message=f"File too large. Maximum size: {MAX_FILE_SIZE / (1024 * 1024):.0f} MB"
            )

        if len(file_content) == 0:
            raise Conflict(message="Empty file uploaded")

        # Generate safe filename and storage path
        safe_filename = _safe_filename(filename)
        storage_path = str(UPLOAD_DIR / safe_filename)

        # Calculate content hash for duplicate detection
        content_hash = hashlib.sha256(file_content).hexdigest()

        # Check for duplicate document
        existing = await self.repository.get_document_by_hash(content_hash)
        if existing is not None:
            return DocumentResponse.model_validate(existing)

        # Save file to storage
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        file_path = UPLOAD_DIR / safe_filename
        file_path.write_bytes(file_content)

        # Create document record
        document = await self.repository.create_document(
            filename=filename,
            storage_path=storage_path,
            title=title or filename,
            uploaded_by=uploaded_by,
            file_size=len(file_content),
            content_type=self._get_content_type(suffix),
            content_hash=content_hash,
            status="processing",
        )

        try:
            # Ingest the document
            await self._ingest_document(document.id, file_path)
        except Exception as exc:
            # Mark document as failed on ingestion error
            await self.repository.update_document_status(document.id, "failed")
            raise

        # Return the document
        document = await self.repository.get_document_by_id(document.id)
        return DocumentResponse.model_validate(document)

    async def _ingest_document(self, document_id: int, file_path: Path) -> None:
        """Ingest a document: extract text, chunk, embed, store."""
        document = await self.repository.get_document_by_id(document_id)
        if document is None:
            raise NotFound(message=f"Document with ID {document_id} not found")

        try:
            # Extract text from file
            text = _extract_text(file_path, document.content_type)

            if not text.strip():
                # No text found — mark as completed with no chunks
                await self.repository.update_document_status(document.id, "completed")
                return

            # Chunk text
            chunks = _chunk_text(text)

            if not chunks:
                await self.repository.update_document_status(document.id, "completed")
                return

            # Generate embeddings for chunks
            embeddings = await self.embedding_client.embed_texts(chunks)

            # Store chunks in database
            for i, (chunk_text, embedding) in enumerate(zip(chunks, embeddings)):
                await self.repository.create_chunk(
                    document_id=document_id,
                    chunk_index=i,
                    content=chunk_text,
                    embedding=embedding,
                    chunk_metadata={"source": document.filename},
                )

            # Mark document as completed
            await self.repository.update_document_status(document.id, "completed")

        except Exception:
            # Mark document as failed
            await self.repository.update_document_status(document.id, "failed")
            raise

    async def get_documents(
        self,
        page: int = 1,
        page_size: int = 20,
    ) -> DocumentListResponse:
        """List uploaded documents with pagination."""
        documents, total = await self.repository.get_documents(page=page, page_size=page_size)
        return DocumentListResponse(
            items=[DocumentResponse.model_validate(d) for d in documents],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_document_by_id(self, document_id: int) -> DocumentResponse:
        """Get a single document by ID."""
        document = await self.repository.get_document_by_id(document_id)
        if document is None:
            raise NotFound(message=f"Document with ID {document_id} not found")
        return DocumentResponse.model_validate(document)

    async def delete_document(self, document_id: int) -> None:
        """Delete a document, its chunks, and the stored file.

        Raises NotFound if the document does not exist.
        """
        document = await self.repository.get_document_by_id(document_id)
        if document is None:
            raise NotFound(message=f"Document with ID {document_id} not found")

        # Delete the stored file
        try:
            file_path = Path(document.storage_path)
            if file_path.exists():
                file_path.unlink()
        except Exception:
            # Log but don't fail — the DB record should still be deleted
            pass

        # Delete from database (cascade deletes chunks)
        await self.repository.delete_document(document_id)

    @staticmethod
    def _get_content_type(extension: str) -> str:
        """Map file extension to MIME content type."""
        mapping = {
            ".txt": "text/plain",
            ".md": "text/markdown",
            ".pdf": "application/pdf",
        }
        return mapping.get(extension, "application/octet-stream")