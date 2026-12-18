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
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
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


async def create_product_via_api(app_client, token, name, category, price, stock, min_stock_level=0):
    """Helper to create a product via API using admin token."""
    resp = await app_client.post(
        "/api/v1/products",
        json={
            "name": name,
            "category": category,
            "purchase_price": str(price - Decimal("10")),
            "selling_price": str(price),
            "available_quantity": stock,
            "min_stock_level": min_stock_level,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, f"Product creation failed: {resp.text}"
    return resp.json()


class FakeLLMClient:
    """Mock LLM client for testing.

    Simulates various LLM behaviors without making real API calls.
    """

    def __init__(self, response_text: str = "This is a test response."):
        self.response_text = response_text
        self.call_count = 0
        self.last_messages = None
        self.last_tools = None

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        self.call_count += 1
        self.last_messages = messages
        self.last_tools = tools
        return {"type": "text", "content": self.response_text}


class FailingLLMClient:
    """Mock LLM client that always raises a connection error."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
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
        tools=None,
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
        tools=None,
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
        tools=None,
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


# ============================================================================
# Tool Calling Tests
# ============================================================================

class ToolCallingLLMClient:
    """Mock LLM that returns a tool call for get_product_stock."""

    def __init__(self, tool_name: str, tool_arguments: dict, final_response: str = "Here is the information you requested."):
        self.response_text = final_response
        self.call_count = 0
        self.last_messages = None
        self.tool_name = tool_name
        self.tool_arguments = tool_arguments

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        self.call_count += 1
        self.last_messages = messages
        self.last_tools = tools

        # First call: return tool call; second call: return final answer
        if self.call_count == 1:
            return {
                "type": "tool_calls",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "name": self.tool_name,
                        "arguments": self.tool_arguments,
                    }
                ],
            }
        return {"type": "text", "content": self.response_text}


class MultiToolCallingLLMClient:
    """Mock LLM that returns multiple tool calls in one response."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        self.call_count = getattr(self, "call_count", 0) + 1
        if self.call_count == 1:
            return {
                "type": "tool_calls",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "name": "get_product_stock",
                        "arguments": '{"product_name": "Rice"}',
                    },
                    {
                        "id": "call_2",
                        "name": "get_low_stock_products",
                        "arguments": "{}",
                    },
                ],
            }
        return {"type": "text", "content": "Here is the combined information."}


class InvalidToolNameLLMClient:
    """Mock LLM that calls a non-existent tool."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        return {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "nonexistent_tool",
                    "arguments": "{}",
                }
            ],
        }


class InvalidToolArgsLLMClient:
    """Mock LLM that calls a tool with invalid JSON arguments."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        return {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_product_stock",
                    "arguments": "not valid json",
                }
            ],
        }


class ToolFailureLLMClient:
    """Mock LLM that calls a tool that will fail execution."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        return {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_product_stock",
                    "arguments": '{"product_name": "nonexistent_product_xyz"}',
                }
            ],
        }


class MaxRoundsLLMClient:
    """Mock LLM that always requests tool calls (to test max rounds)."""

    async def chat_completion(
        self,
        messages,
        model=None,
        temperature=0.7,
        max_tokens=1000,
        tools=None,
    ):
        return {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": "call_1",
                    "name": "get_product_stock",
                    "arguments": '{"product_name": "Rice"}',
                }
            ],
        }


class TestChatToolCalling:
    """Tool calling tests for the AI assistant."""

    async def _make_client_with_llm(self, llm_client):
        """Create a test client with a custom LLM client dependency override."""
        from tests.auth_test_routes import router as test_auth_router

        app = create_app()
        app.include_router(test_auth_router, prefix="/api/v1/auth")
        app.dependency_overrides[get_llm_client] = lambda: llm_client
        transport = ASGITransport(app=app)
        return AsyncClient(transport=transport, base_url="http://testserver")

    async def test_product_stock_tool(self, app_client):
        """LLM calls get_product_stock tool and returns result."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        # First create a product via API
        await app_client.post(
            "/api/v1/products",
            json={
                "name": "Basmati Rice",
                "category": "Rice",
                "purchase_price": "50.00",
                "selling_price": "80.00",
                "available_quantity": 25,
                "min_stock_level": 10,
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )

        async with await self._make_client_with_llm(
            ToolCallingLLMClient(
                tool_name="get_product_stock",
                tool_arguments='{"product_name": "Basmati Rice"}',
                final_response="There are 25 packets of Basmati Rice available.",
            )
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "How much Basmati Rice do I have?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert "25" in data["message"]

    async def test_low_stock_tool(self, app_client):
        """LLM calls get_low_stock_products tool."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        # Create a low stock product
        await create_product_via_api(
            app_client, admin_token, "Sugar Test", "Grains", Decimal("40.00"), 3, min_stock_level=10
        )

        async with await self._make_client_with_llm(
            ToolCallingLLMClient(
                tool_name="get_low_stock_products",
                tool_arguments="{}",
                final_response="You have 1 product with low stock: Sugar (3 packets).",
            )
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "What products have low stock?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert "Sugar" in data["message"]

    async def test_sales_total_today_tool(self, app_client):
        """LLM calls get_sales_total for today."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            ToolCallingLLMClient(
                tool_name="get_sales_total",
                tool_arguments='{"period": "today"}',
                final_response="Your total sales today are ৳500.00 from 2 sales.",
            )
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "What were my total sales today?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert "500.00" in data["message"]

    async def test_sales_total_month_tool(self, app_client):
        """LLM calls get_sales_total for this month."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            ToolCallingLLMClient(
                tool_name="get_sales_total",
                tool_arguments='{"period": "this_month"}',
                final_response="Your total sales this month are ৳15000.00 from 45 sales.",
            )
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "What were my total sales this month?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert "15000.00" in data["message"]

    async def test_search_products_tool(self, app_client):
        """LLM calls search_products tool."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Basmati Rice Test", "Rice", Decimal("100.00"), 50
        )

        async with await self._make_client_with_llm(
            ToolCallingLLMClient(
                tool_name="search_products",
                tool_arguments='{"query": "Basmati"}',
                final_response="I found Basmati Rice with 50 packets available.",
            )
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Do you have Basmati Rice?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        assert "Basmati Rice" in data["message"]

    async def test_invalid_tool_name(self, app_client):
        """LLM calls a non-existent tool returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            InvalidToolNameLLMClient()
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Do something"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503
        data = resp.json()
        assert data["error"]["code"] == "tool_error"

    async def test_invalid_tool_arguments(self, app_client):
        """LLM calls tool with invalid JSON arguments returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            InvalidToolArgsLLMClient()
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Look up rice stock"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503

    async def test_tool_execution_failure(self, app_client):
        """Tool that fails execution returns 503."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            ToolFailureLLMClient()
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "Look up nonexistent product"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 503

    async def test_max_tool_rounds(self, app_client):
        """LLM keeps calling tools - max rounds reached returns answer."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        async with await self._make_client_with_llm(
            MaxRoundsLLMClient()
        ) as ac:
            resp = await ac.post(
                "/api/v1/chat",
                json={"messages": [{"role": "user", "content": "How much rice do I have?"}]},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data
        # Should get a fallback message after max rounds
        assert "request" in data["message"].lower()