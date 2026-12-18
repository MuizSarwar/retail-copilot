"""Chat tests (Part 12).

Tests cover LLM chat functionality:

- Successful single-turn chat
- Successful multi-turn chat
- Empty user message rejection
- Invalid history roles rejection
- History exceeding size limit rejection
- Excessively large conversation content rejection
- LLM connection failure handling
- LLM timeout handling
- LLM rate-limit response handling
- Unexpected provider failure handling
- Unauthenticated request rejection
- Admin and employee access

Uses a fake LLM client (no real Groq API calls).
Uses the isolated retail_copilot_test database (APP_ENV=testing).
Never uses the development DATABASE_URL.
"""

import time
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import engine
from app.main import create_app
from app.modules.chat.dependencies.chat import get_llm_client
from app.modules.chat.schemas.chat import ChatMessage, ChatRequest
from app.modules.chat.services.chat_service import ChatService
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


class FakeLLMClient:
    """Mock LLM client for testing.

    Simulates various LLM behaviors without making real API calls.
    """

    def __init__(self, response_text: str = "This is a test response."):
        self.response_text = response_text
        self.call_count = 0
        self.last_messages = None

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
    ):
        self.call_count += 1
        self.last_messages = messages
        return self.response_text


class FailingLLMClient:
    """Mock LLM client that always raises a connection error."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
    ):
        raise ConnectionError("Connection refused")


class TimeoutLLMClient:
    """Mock LLM client that always raises a timeout error."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
    ):
        raise TimeoutError("Request timed out")


class RateLimitLLMClient:
    """Mock LLM client that raises a rate-limit error."""

    class RateLimitError(Exception):
        pass

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
    ):
        raise self.RateLimitError("Rate limit exceeded")


class UnexpectedErrorLLMClient:
    """Mock LLM client that raises an unexpected error."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
    ):
        raise ValueError("Unexpected provider error")


@pytest.fixture
async def app_client():
    """Create a test client with the full FastAPI app.

    Includes test-only authorization routes.
    Disposes the database engine after each test.
    Uses a fake LLM client by default.
    """
    from tests.auth_test_routes import router as test_auth_router

    app = create_app()
    app.include_router(test_auth_router, prefix="/api/v1/auth")

    # Override the LLM client dependency with a fake
    fake_client = FakeLLMClient()
    app.dependency_overrides[get_llm_client] = lambda: fake_client

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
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
        user = await repo.create(admin_email, hash_password("AdminPass123!"), role.id)
        await session.commit()

        role = await repo.get_role_by_name("employee")
        user = await repo.create(emp_email, hash_password("EmpPass123!"), role.id)
        await session.commit()

    admin_token = await login_and_get_token(app_client, admin_email, "AdminPass123!")
    emp_token = await login_and_get_token(app_client, emp_email, "EmpPass123!")

    return admin_token, emp_token


class TestChatBasic:
    """POST /api/v1/chat - Basic functionality"""

    async def test_successful_chat(self, app_client):
        """Successful single-turn chat returns 200 with response."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={
                "messages": [
                    {"role": "user", "content": "How do I manage inventory?"}
                ],
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert data["role"] == "assistant"
        assert data["message"] == "This is a test response."

    async def test_multi_turn_chat(self, app_client):
        """Multi-turn chat preserves conversation history."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={
                "messages": [
                    {"role": "user", "content": "What products do I have?"},
                    {"role": "assistant", "content": "I don't have access to your inventory."},
                    {"role": "user", "content": "Can you help me understand stock levels?"},
                ],
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["role"] == "assistant"

    async def test_empty_user_message_rejected(self, app_client):
        """Empty user message returns 422 (Pydantic validation)."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": ""}]},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 422

    async def test_invalid_role_rejected(self, app_client):
        """Invalid role in history returns 422 (Pydantic validation)."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={
                "messages": [
                    {"role": "system", "content": "You are a helpful assistant"},
                    {"role": "user", "content": "Hello"},
                ],
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 422

    async def test_too_many_messages_rejected(self, app_client):
        """More than 20 messages returns 409 Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        messages = []
        for i in range(21):
            messages.append({"role": "user", "content": f"Message {i}"})

        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": messages},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        data = resp.json()
        assert data["error"]["code"] == "conflict"

    async def test_excessively_large_content_rejected(self, app_client):
        """Excessively large message content returns 409 Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={
                "messages": [
                    {"role": "user", "content": "A" * 4001}
                ],
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        data = resp.json()
        assert data["error"]["code"] == "conflict"

    async def test_empty_message_list_rejected(self, app_client):
        """Empty messages list returns 422 (Pydantic validation)."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": []},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 422


class TestChatLLMFailures:
    """LLM failure handling tests"""

class TestChatLLMFailures:
    """LLM failure handling tests"""

    async def _make_client_with_llm(self, llm_client):
        """Create a test client with a custom LLM client dependency override."""
        from tests.auth_test_routes import router as test_auth_router

        app = create_app()
        app.include_router(test_auth_router, prefix="/api/v1/auth")
        app.dependency_overrides[get_llm_client] = lambda: llm_client
        transport = ASGITransport(app=app)
        return AsyncClient(transport=transport, base_url="http://testserver")

    async def test_llm_connection_failure(self, app_client):
        """LLM connection error returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(FailingLLMClient()) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Hello"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503
        data = resp.json()
        assert data["error"]["code"] == "llm_error"

    async def test_llm_timeout(self, app_client):
        """LLM timeout returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(TimeoutLLMClient()) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Hello"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503

    async def test_llm_rate_limit(self, app_client):
        """LLM rate limit returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(RateLimitLLMClient()) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Hello"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503

    async def test_llm_unexpected_error(self, app_client):
        """Unexpected LLM error returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(UnexpectedErrorLLMClient()) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Hello"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503


class TestChatAuth:
    """Authentication tests for chat endpoint"""

    async def test_unauthenticated_rejected(self, app_client):
        """Missing token returns 401."""
        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )
        assert resp.status_code == 401

    async def test_admin_access(self, app_client):
        """Admin can access chat endpoint."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200

    async def test_employee_access(self, app_client):
        """Employee can access chat endpoint."""
        _, emp_token = await seed_admin_and_employee(app_client)

        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200

    async def test_invalid_token_rejected(self, app_client):
        """Invalid token returns 401."""
        resp = await app_client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
            headers={"Authorization": "Bearer invalid-token"},
        )
        assert resp.status_code == 401