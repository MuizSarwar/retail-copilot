"""Document ingestion script.

Ingests documents from a local folder into the Retail Copilot RAG system.
Uses the same ingestion service as the API, ensuring consistent processing.

Usage:
    uv run python scripts/ingest_documents.py <directory>
    uv run python scripts/ingest_documents.py ./sample_documents
"""

import asyncio
import sys
from pathlib import Path

from app.core.database import SessionLocal
from app.modules.documents.repositories.document_repository import DocumentRepository
from app.modules.documents.services.document_service import DocumentService
from app.integrations.embeddings.client import EmbeddingClient


async def ingest_directory(directory_path: str) -> None:
    """Ingest all supported documents from a directory.

    Args:
        directory_path: Path to the directory containing documents.
    """
    directory = Path(directory_path)
    if not directory.exists():
        print(f"Error: Directory '{directory_path}' does not exist.")
        sys.exit(1)

    # Supported extensions
    supported_extensions = {".txt", ".md", ".pdf"}

    # Find all supported files
    files = []
    for ext in supported_extensions:
        files.extend(directory.glob(f"*{ext}"))
        files.extend(directory.glob(f"*{ext.upper()}"))

    if not files:
        print(f"No supported documents found in '{directory_path}'")
        print(f"  Supported extensions: {', '.join(supported_extensions)}")
        return

    print(f"Found {len(files)} document(s) to ingest from '{directory_path}'")
    print()

    async with SessionLocal() as session:
        repository = DocumentRepository(session=session)
        service = DocumentService(
            repository=repository,
            embedding_client=None,  # Will be set below
        )

        # We need to create the embedding client here since it doesn't need a DB session
        from app.integrations.embeddings.client import EmbeddingClient

        service = DocumentService(
            repository=repository,
            embedding_client=EmbeddingClient(),
        )

        processed = 0
        skipped = 0
        failed = 0

        for file_path in sorted(files):
            try:
                # Read file content
                file_content = file_path.read_bytes()

                # Check for duplicate content
                import hashlib

                content_hash = hashlib.sha256(file_content).hexdigest()

                existing = await repository.get_document_by_hash(content_hash)
                if existing is not None:
                    print(f"  SKIP: {file_path.name} (already ingested)")
                    skipped += 1
                    continue

                # Upload and ingest the document
                document = await service.upload_document(
                    file_content=file_content,
                    filename=file_path.name,
                    uploaded_by=1,  # Admin user ID - in production this would come from auth
                    title=file_path.stem,
                )

                print(f"  OK:   {file_path.name} (ID: {document.id}, status: {document.status})")
                processed += 1

            except Exception as exc:
                print(f"  FAIL: {file_path.name} - {exc}")
                failed += 1

    print()
    print("=" * 50)
    print(f"Ingestion complete:")
    print(f"  Processed: {processed}")
    print(f"  Skipped:   {skipped} (already ingested)")
    print(f"  Failed:    {failed}")
    print(f"  Total:     {processed + skipped + failed}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/ingest_documents.py <directory>")
        print()
        print("Example:")
        print("  python scripts/ingest_documents.py ./sample_documents")
        sys.exit(1)

    asyncio.run(ingest_directory(sys.argv[1]))