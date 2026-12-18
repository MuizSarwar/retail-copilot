"""Sales and stock increase tests (Part 10).

Tests cover:
- Sale creation with stock decrease
- Bill and line-total calculation
- Correct stock decrease
- Insufficient stock rejection
- Unknown product rejection
- Transaction rollback when sale fails after processing multiple products
- Employee cannot create sales or increase stock
- Sales history, filtering, pagination, and individual sale retrieval
- Successful stock increase and invalid stock increase

Uses the isolated retail_copilot_test database (APP_ENV=testing).
Never uses the development DATABASE_URL.
"""

import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import engine
from app.main import create_app
from tests.auth_test_routes import router as test_auth_router


def unique_email(base: str) -> str:
    """Generate a unique email address using a timestamp suffix."""
    return f"{base}.{int(time.time() * 1000)}@test.com"


async def create_user_via_repo(email: str, password: str, role_name: str):
    """Create a user directly via UserRepository (for test setup only).

    Bypasses the API to create users with specific roles, including admin.
    """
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
    Cleans up sales, sale_items, and products after each test
    to ensure test isolation.
    """
    from tests.auth_test_routes import router as test_auth_router

    app = create_app()
    app.include_router(test_auth_router, prefix="/api/v1/auth")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    # Clean up sales, sale_items, and products after each test
    from app.core.database import SessionLocal
    from app.modules.sales.models.sale import Sale
    from app.modules.sales.models.sale_item import SaleItem
    from app.modules.products.models.product import Product
    from sqlalchemy import delete

    async with SessionLocal() as session:
        await session.execute(delete(SaleItem))
        await session.execute(delete(Sale))
        await session.execute(delete(Product))
        await session.commit()
    await engine.dispose()


async def seed_admin_and_employee(app_client):
    """Create an admin and an employee user, return their tokens."""
    admin_email = unique_email("admin")
    emp_email = unique_email("emp")

    await create_user_via_repo(admin_email, "SecurePass123!", "admin")
    await create_user_via_repo(emp_email, "SecurePass123!", "employee")

    admin_token = await login_and_get_token(app_client, admin_email, "SecurePass123!")
    emp_token = await login_and_get_token(app_client, emp_email, "SecurePass123!")

    return admin_token, emp_token


async def create_product_via_api(app_client, token, name, category, price, stock, min_stock=0):
    """Helper to create a product via API using admin token."""
    resp = await app_client.post(
        "/api/v1/products",
        json={
            "name": name,
            "category": category,
            "purchase_price": str(price - Decimal("10")),
            "selling_price": str(price),
            "available_quantity": stock,
            "min_stock_level": min_stock,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, f"Product creation failed: {resp.text}"
    return resp.json()


class TestSaleCreation:
    """POST /api/v1/sales"""

    async def test_admin_creates_sale(self, app_client):
        """Admin can create a sale → 201."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        # Create a product
        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 3}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["total_amount"] == "300.00"
        assert len(data["items"]) == 1
        assert data["items"][0]["quantity"] == 3
        assert data["items"][0]["unit_price"] == "100.00"
        assert data["items"][0]["line_total"] == "300.00"

    async def test_employee_cannot_create_sale(self, app_client):
        """Employee cannot create a sale → 403."""
        _, emp_token = await seed_admin_and_employee(app_client)

        # Create a product using ADMIN token (employees can't create products)
        admin_token, _ = await seed_admin_and_employee(app_client)
        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 3}
                ]
            },
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert response.status_code == 403

    async def test_sale_decreases_stock(self, app_client):
        """Sale decreases product stock."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )
        initial_stock = product["available_quantity"]

        await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 10}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )

        # Check stock decreased
        resp = await app_client.get(
            f"/api/v1/products/{product['id']}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["available_quantity"] == initial_stock - 10

    async def test_insufficient_stock_rejected(self, app_client):
        """Insufficient stock → 409 Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Low Stock Item", "Rice",
            Decimal("100.00"), 2
        )

        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 10}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 409
        data = response.json()
        assert data["error"]["code"] == "conflict"
        assert "insufficient" in data["error"]["message"].lower()

    async def test_unknown_product_rejected(self, app_client):
        """Unknown product → 404."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": 99999, "quantity": 1}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 404

    async def test_duplicate_product_ids_rejected(self, app_client):
        """Duplicate product IDs in one request → 409."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 2},
                    {"product_id": product["id"], "quantity": 3}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 409
        data = response.json()
        assert data["error"]["code"] == "conflict"

    async def test_transaction_rollback_on_failure(self, app_client):
        """Sale fails after processing multiple products → all changes rolled back."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        # Create two products
        product_a = await create_product_via_api(
            app_client, admin_token, "Product A", "Rice",
            Decimal("100.00"), 10
        )
        product_b = await create_product_via_api(
            app_client, admin_token, "Product B", "Rice",
            Decimal("200.00"), 10
        )

        # Try to create sale with product A (enough stock) and product C (unknown)
        response = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product_a["id"], "quantity": 5},
                    {"product_id": 99999, "quantity": 1}  # unknown product
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 404

        # Verify product A stock was NOT decreased (rollback)
        resp = await app_client.get(
            f"/api/v1/products/{product_a['id']}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["available_quantity"] == 10  # unchanged


class TestSalesHistory:
    """GET /api/v1/sales"""

    async def test_both_roles_can_list_sales(self, app_client):
        """Both admin and employee can list sales → 200."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        # Create a sale as admin
        await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 2}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )

        # Employee can list sales
        resp = await app_client.get(
            "/api/v1/sales",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200

        # Admin can list sales
        resp = await app_client.get(
            "/api/v1/sales",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200

    async def test_retrieve_single_sale(self, app_client):
        """GET /api/v1/sales/{id} returns sale with items."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        create_resp = await app_client.post(
            "/api/v1/sales",
            json={
                "items": [
                    {"product_id": product["id"], "quantity": 3}
                ]
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        sale_id = create_resp.json()["id"]

        resp = await app_client.get(
            f"/api/v1/sales/{sale_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == sale_id
        assert len(data["items"]) == 1
        assert data["items"][0]["product_id"] == product["id"]

    async def test_missing_sale_returns_404(self, app_client):
        """Missing sale → 404."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        response = await app_client.get(
            "/api/v1/sales/99999",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 404

    async def test_sales_pagination(self, app_client):
        """Sales list supports pagination."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 50
        )

        # Create 5 sales
        for i in range(5):
            await app_client.post(
                "/api/v1/sales",
                json={
                    "items": [
                        {"product_id": product["id"], "quantity": 1}
                    ]
                },
                headers={"Authorization": f"Bearer {admin_token}"},
            )

        resp = await app_client.get(
            "/api/v1/sales?page=1&page_size=3",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 5
        assert data["page"] == 1
        assert data["page_size"] == 3
        assert len(data["items"]) == 3


class TestStockIncrease:
    """POST /api/v1/stock-increase"""

    async def test_admin_increases_stock(self, app_client):
        """Admin can increase stock → 201."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 10
        )

        response = await app_client.post(
            "/api/v1/stock-increase",
            json={
                "product_id": product["id"],
                "quantity": 25
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["product_id"] == product["id"]
        assert data["previous_quantity"] == 10
        assert data["added_quantity"] == 25
        assert data["new_quantity"] == 35

    async def test_employee_cannot_increase_stock(self, app_client):
        """Employee cannot increase stock → 403."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 10
        )

        response = await app_client.post(
            "/api/v1/stock-increase",
            json={
                "product_id": product["id"],
                "quantity": 25
            },
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert response.status_code == 403

    async def test_stock_increase_unknown_product(self, app_client):
        """Unknown product → 404."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        response = await app_client.post(
            "/api/v1/stock-increase",
            json={
                "product_id": 99999,
                "quantity": 25
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 404

    async def test_stock_increase_invalid_quantity(self, app_client):
        """Invalid quantity (zero or negative) → 422."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Test Rice", "Rice",
            Decimal("100.00"), 10
        )

        response = await app_client.post(
            "/api/v1/stock-increase",
            json={
                "product_id": product["id"],
                "quantity": 0
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 422
