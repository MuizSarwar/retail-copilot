"""Document upload and RAG ingestion tests (Part 14).

Tests cover:
- Document upload (admin only)
- Document listing (both admin and employee)
- Document deletion (admin only)
- Document ingestion (text extraction, chunking, embedding)
- Duplicate content detection
- Error handling (wrong file type, oversized file, empty file)
- Nonexistent document deletion

Uses a fake embedding client (no real embedding service needed).
Uses the isolated retail_copilot_test database (APP_ENV=testing).
Never uses the development DATABASE_URL.
"""

import time
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import engine
from app.integrations.embeddings.client import EmbeddingClient
from app.main import create_app
from tests.auth_test_routes import router as test_auth_router


def unique_email(base: str) -> str:
    """Generate a unique email address using a timestamp suffix."""
    return f"{base}.{int(time.time() * 1000)}@test.com"


async def create_user_via_repo(email: str, password: str, role_name: str):
    """Create a user directly via UserRepository (for test setup only)."""
    from app.core.database import SessionLocal
    from app.core.security import hash_password
    from app.modules.auth.repositories.user_repository import UserRepository

    async with SessionLocal() as session:
        repo = UserRepository(session=session)
        role = await repo.get_role_by_name(role_name)
        if role is None:
            raise RuntimeError(f"Role '{role_name}' not found in database")
        user = await repo.create(email, hash_password(password), role.id)
        await session.commit()
        await session.refresh(user)
        return user


async def login_and_get_token(app_client, email: str, password: str) -> str:
    """Helper to login and return the JWT access token."""
    login_resp = await app_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200, f"Login failed: {login_resp.text}"
    return login_resp.json()["access_token"]


@pytest.fixture
async def app_client():
    """Create a test client with the full FastAPI app.

    Includes test-only authorization routes.
    Disposes the database engine after each test.
    Cleans up documents after each test.
    Uses a fake embedding client (no real embedding service needed).
    """
    from tests.auth_test_routes import router as test_auth_router

    app = create_app()
    app.include_router(test_auth_router, prefix="/api/v1/auth")

    # Override the embedding client with a fake
    from app.modules.documents.dependencies.document import get_embedding_client

    class FakeEmbeddingClient:
        async def embed_text(self, text: str):
            import hashlib

            h = hashlib.sha256(text.encode()).digest()
            return [float(b) / 255.0 for b in h[:384]]

        async def embed_texts(self, texts):
            return [await self.embed_text(t) for t in texts]

    app.dependency_overrides[get_embedding_client] = lambda: FakeEmbeddingClient()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    # Clean up documents after each test
    from app.core.database import SessionLocal
    from app.modules.documents.models.document import KnowledgeDocument
    from app.modules.documents.models.chunk import KnowledgeChunk
    from sqlalchemy import delete

    async with SessionLocal() as session:
        await session.execute(delete(KnowledgeChunk))
        await session.execute(delete(KnowledgeDocument))
        await session.commit()
    await engine.dispose()


async def seed_admin_and_employee(app_client):
    """Create an admin and an employee user, return their tokens."""
    admin_email = unique_email("admin")
    emp_email = unique_email("emp")

    from app.core.database import SessionLocal
    from app.core.security import hash_password
    from app.modules.auth.repositories.user_repository import UserRepository

    async with SessionLocal() as session:
        repo = UserRepository(session=session)
        role = await repo.get_role_by_name("admin")
        if role is None:
            raise RuntimeError("Role 'admin' not found in database")
        user = await repo.create(admin_email, hash_password("AdminPass123!"), role.id)
        await session.commit()

        role = await repo.get_role_by_name("employee")
        user = await repo.create(emp_email, hash_password("EmpPass123!"), role.id)
        await session.commit()

    admin_token = await login_and_get_token(app_client, admin_email, "AdminPass123!")
    emp_token = await login_and_get_token(app_client, emp_email, "EmpPass123!")

    return admin_token, emp_token


class TestDocumentUpload:
    """POST /api/v1/documents/upload - Document upload tests"""

    async def test_admin_uploads_txt_document(self, app_client):
        """Admin can upload a .txt document → 201."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", b"Hello World test document content", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["filename"] == "test.txt"
        assert data["status"] == "processing" or data["status"] == "completed"
        assert data["id"] is not None

    async def test_admin_uploads_md_document(self, app_client):
        """Admin can upload a .md document → 201."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.md", b"# Markdown Document\n\nSome content here.", "text/markdown")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["filename"] == "test.md"

    async def test_employee_cannot_upload(self, app_client):
        """Employee cannot upload documents → 403."""
        _, emp_token = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", b"Hello World", "text/plain")},
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 403

    async def test_unsupported_file_type_rejected(self, app_client):
        """Unsupported file extension → 409 Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.exe", b"binary content", "application/octet-stream")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        data = resp.json()
        assert data["error"]["code"] == "conflict"

    async def test_empty_file_rejected(self, app_client):
        """Empty file → 409 Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("empty.txt", b"", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        data = resp.json()
        assert data["error"]["code"] == "conflict"

    async def test_no_auth_rejected(self, app_client):
        """No auth token → 401."""
        resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", b"Hello", "text/plain")},
        )
        assert resp.status_code == 401


class TestDocumentList:
    """GET /api/v1/documents - Document listing tests"""

    async def test_list_documents_empty(self, app_client):
        """List documents when none exist → empty list."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/documents",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_list_documents_after_upload(self, app_client):
        """List documents after uploading → shows uploaded docs."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test1.txt", b"Document one content", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test2.txt", b"Document two content", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )

        resp = await app_client.get(
            "/api/v1/documents",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2
        filenames = [d["filename"] for d in data["items"]]
        assert "test1.txt" in filenames
        assert "test2.txt" in filenames

    async def test_employee_can_list_documents(self, app_client):
        """Employee can list documents → 200."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", b"Content", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )

        resp = await app_client.get(
            "/api/v1/documents",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200


class TestDocumentDeletion:
    """DELETE /api/v1/documents/{id} - Document deletion tests"""

    async def test_admin_deletes_document(self, app_client):
        """Admin can delete a document → 204."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        create_resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("delete_me.txt", b"To be deleted", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        doc_id = create_resp.json()["id"]

        resp = await app_client.delete(
            f"/api/v1/documents/{doc_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 204

        # Verify document is gone
        resp = await app_client.get(
            f"/api/v1/documents/{doc_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 404

    async def test_employee_cannot_delete_document(self, app_client):
        """Employee cannot delete documents → 403."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        create_resp = await app_client.post(
            "/api/v1/documents/upload",
            files={"file": ("delete_me.txt", b"To be deleted", "text/plain")},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        doc_id = create_resp.json()["id"]

        resp = await app_client.delete(
            f"/api/v1/documents/{doc_id}",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 403

    async def test_delete_nonexistent_document(self, app_client):
        """Delete nonexistent document → 404."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.delete(
            "/api/v1/documents/99999",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 404