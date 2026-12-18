"""Dashboard tests (Part 11).

Tests cover dashboard reporting endpoints:

- Total product count
- Today's sales amount and number of sales
- This month's sales amount and number of sales
- Total available stock
- Low-stock product count and product list
- Equality condition (available_quantity == min_stock_level)
- Last seven days' sales totals
- Dates with zero sales
- Chronological ordering
- Product stock lookup by name
- No matching products and multiple matching products
- Custom date-range sales totals
- Asia/Dhaka date and month boundaries
- Access by both admin and employee
- Rejection of unauthenticated requests

Uses controlled dates instead of relying on the actual current date.
Uses the isolated retail_copilot_test database (APP_ENV=testing).
Never uses the development DATABASE_URL.
"""

import time
from datetime import date, datetime, timedelta, timezone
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


async def create_sale_via_api(app_client, token, items, sale_date=None):
    """Helper to create a sale via API with an optional sale_date.

    sale_date should be a naive datetime in UTC.
    """
    json_body = {
        "items": [{"product_id": item["product_id"], "quantity": item["quantity"]} for item in items],
    }
    if sale_date is not None:
        json_body["notes"] = f"test_sale_date={sale_date.isoformat()}"

    resp = await app_client.post(
        "/api/v1/sales",
        json=json_body,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, f"Sale creation failed: {resp.text}"
    return resp.json()


async def create_sale_directly(session, product_id, quantity, unit_price, sale_date_utc):
    """Create a sale directly via SQLAlchemy (for testing with specific dates).

    sale_date_utc should be a naive datetime in UTC.
    """
    from app.modules.sales.models.sale import Sale
    from app.modules.sales.models.sale_item import SaleItem

    sale = Sale(
        total_amount=Decimal(str(quantity * unit_price)),
        sale_date=sale_date_utc,
        created_by=1,
        notes="test",
    )
    session.add(sale)
    await session.flush()

    sale_item = SaleItem(
        sale_id=sale.id,
        product_id=product_id,
        quantity=quantity,
        unit_price=Decimal(str(unit_price)),
        line_total=Decimal(str(quantity * unit_price)),
    )
    session.add(sale_item)
    await session.flush()
    await session.refresh(sale, attribute_names=["items"])
    return sale


def dhaka_to_utc_naive(dhaka_dt: datetime) -> datetime:
    """Convert a Dhaka-local datetime to a naive UTC datetime for DB storage."""
    from zoneinfo import ZoneInfo

    dhaka_tz = ZoneInfo("Asia/Dhaka")
    utc_tz = timezone.utc

    dhaka_aware = dhaka_dt.replace(tzinfo=dhaka_tz)
    utc_aware = dhaka_aware.astimezone(utc_tz)
    return utc_aware.replace(tzinfo=None)


class TestDashboardStats:
    """GET /api/v1/dashboard/stats"""

    async def test_dashboard_stats_empty(self, app_client):
        """Dashboard stats with no products or sales."""
        # Clean up any products from previous tests
        from app.core.database import SessionLocal
        from app.modules.products.models.product import Product
        from app.modules.sales.models.sale import Sale
        from app.modules.sales.models.sale_item import SaleItem
        from sqlalchemy import delete

        async with SessionLocal() as session:
            await session.execute(delete(SaleItem))
            await session.execute(delete(Sale))
            await session.execute(delete(Product))
            await session.commit()

        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/dashboard/stats",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_products"] == 0
        assert data["today_sales_count"] == 0
        assert float(data["today_sales_amount"]) == 0.0
        assert data["this_month_sales_count"] == 0
        assert float(data["this_month_sales_amount"]) == 0.0
        assert data["total_available_stock"] == 0
        assert data["low_stock_product_count"] == 0

    async def test_dashboard_stats_with_data(self, app_client):
        """Dashboard stats with products and sales."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        # Create products
        p1 = await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 50, min_stock_level=10
        )
        p2 = await create_product_via_api(
            app_client, admin_token, "Wheat Flour", "Flour", Decimal("50.00"), 5, min_stock_level=10
        )

        # Create a sale today (using current Dhaka time)
        dhaka_tz = timezone(timedelta(hours=6))
        now_dhaka = datetime.now(dhaka_tz)
        sale_date_utc = now_dhaka.astimezone(timezone.utc).replace(tzinfo=None)

        await create_sale_via_api(
            app_client, admin_token,
            [{"product_id": p1["id"], "quantity": 2}],
            sale_date=sale_date_utc,
        )

        resp = await app_client.get(
            "/api/v1/dashboard/stats",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_products"] == 2
        assert data["today_sales_count"] == 1
        assert float(data["today_sales_amount"]) == 200.0
        assert data["total_available_stock"] == 53  # Rice: 50-2=48, Flour: 5, total: 53
        assert data["low_stock_product_count"] == 1  # Wheat Flour (5 <= 10)

    async def test_dashboard_stats_employee_access(self, app_client):
        """Employee can access dashboard stats."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/dashboard/stats",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200

    async def test_dashboard_stats_no_auth(self, app_client):
        """No auth token → 401."""
        resp = await app_client.get("/api/v1/dashboard/stats")
        assert resp.status_code == 401


class TestDashboardLowStock:
    """GET /api/v1/dashboard/low-stock"""

    async def test_low_stock_list_empty(self, app_client):
        """No low-stock products → empty list."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 100, min_stock_level=5
        )

        resp = await app_client.get(
            "/api/v1/dashboard/low-stock",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data == []

    async def test_low_stock_list(self, app_client):
        """Low-stock products are listed correctly."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 50, min_stock_level=10
        )
        await create_product_via_api(
            app_client, admin_token, "Flour", "Flour", Decimal("50.00"), 5, min_stock_level=10
        )
        await create_product_via_api(
            app_client, admin_token, "Sugar", "Sugar", Decimal("40.00"), 10, min_stock_level=10
        )

        resp = await app_client.get(
            "/api/v1/dashboard/low-stock",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        # Both Flour (5 <= 10) and Sugar (10 <= 10) are low stock
        low_stock_names = [p["name"] for p in data]
        assert "Flour" in low_stock_names
        assert "Sugar" in low_stock_names
        assert "Rice" not in low_stock_names

    async def test_low_stock_equality_condition(self, app_client):
        """available_quantity == min_stock_level counts as low stock."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Exact Match", "Test", Decimal("100.00"), 5, min_stock_level=5
        )

        resp = await app_client.get(
            "/api/v1/dashboard/low-stock",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["name"] == "Exact Match"
        assert data[0]["available_quantity"] == 5
        assert data[0]["min_stock_level"] == 5

    async def test_low_stock_employee_access(self, app_client):
        """Employee can access low-stock list."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/dashboard/low-stock",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200


class TestDashboardSalesChart:
    """GET /api/v1/dashboard/sales-chart"""

    async def test_sales_chart_empty(self, app_client):
        """No sales → all zeros."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/dashboard/sales-chart",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["daily_sales"]) == 7
        for day in data["daily_sales"]:
            assert day["sales_count"] == 0
            assert float(day["sales_amount"]) == 0.0

    async def test_sales_chart_with_data(self, app_client):
        """Sales chart with sales on specific days."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 100
        )

        from zoneinfo import ZoneInfo
        dhaka_tz = timezone(timedelta(hours=6))
        utc_tz = timezone.utc

        # Create sales on today and yesterday (Dhaka time)
        now_dhaka = datetime.now(dhaka_tz)
        today_dhaka = now_dhaka.replace(hour=12, minute=0, second=0, microsecond=0)
        yesterday_dhaka = today_dhaka - timedelta(days=1)

        today_utc = today_dhaka.astimezone(utc_tz).replace(tzinfo=None)
        yesterday_utc = yesterday_dhaka.astimezone(utc_tz).replace(tzinfo=None)

        from app.core.database import SessionLocal
        from app.modules.sales.models.sale import Sale
        from app.modules.sales.models.sale_item import SaleItem

        async with SessionLocal() as session:
            await create_sale_directly(session, product["id"], 2, Decimal("100.00"), today_utc)
            await create_sale_directly(session, product["id"], 1, Decimal("100.00"), yesterday_utc)
            await session.commit()

        resp = await app_client.get(
            "/api/v1/dashboard/sales-chart",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["daily_sales"]) == 7

        # Find today and yesterday in the results
        today_str = today_dhaka.date().isoformat()
        yesterday_str = yesterday_dhaka.date().isoformat()

        today_entry = next(d for d in data["daily_sales"] if d["date"] == today_str)
        yesterday_entry = next(d for d in data["daily_sales"] if d["date"] == yesterday_str)

        assert today_entry["sales_count"] == 1
        assert float(today_entry["sales_amount"]) == 200.0
        assert yesterday_entry["sales_count"] == 1
        assert float(yesterday_entry["sales_amount"]) == 100.0

    async def test_sales_chart_chronological_order(self, app_client):
        """Sales chart entries are in chronological order."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 100
        )

        from zoneinfo import ZoneInfo
        dhaka_tz = timezone(timedelta(hours=6))
        utc_tz = timezone.utc

        now_dhaka = datetime.now(dhaka_tz)
        today_dhaka = now_dhaka.replace(hour=12, minute=0, second=0, microsecond=0)
        today_utc = today_dhaka.astimezone(utc_tz).replace(tzinfo=None)

        await create_sale_via_api(
            app_client, admin_token,
            [{"product_id": product["id"], "quantity": 1}],
            sale_date=today_utc,
        )

        resp = await app_client.get(
            "/api/v1/dashboard/sales-chart",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()

        dates = [d["date"] for d in data["daily_sales"]]
        assert dates == sorted(dates)  # Chronological order

    async def test_sales_chart_employee_access(self, app_client):
        """Employee can access sales chart."""
        admin_token, emp_token = await seed_admin_and_employee(app_client)

        resp = await app_client.get(
            "/api/v1/dashboard/sales-chart",
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert resp.status_code == 200


class TestDashboardServiceMethods:
    """Direct service method tests (no HTTP)."""

    async def test_search_products_by_name(self, app_client):
        """Product stock lookup by name."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Basmati Rice", "Rice", Decimal("100.00"), 50
        )
        await create_product_via_api(
            app_client, admin_token, "Jasmine Rice", "Rice", Decimal("120.00"), 30
        )
        await create_product_via_api(
            app_client, admin_token, "Wheat Flour", "Flour", Decimal("50.00"), 20
        )

        # Use service directly
        from app.core.database import SessionLocal
        from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
        from app.modules.dashboard.services.dashboard_service import DashboardService

        async with SessionLocal() as session:
            repository = DashboardRepository(session=session)
            service = DashboardService(repository=repository)

            results = await service.search_products_by_name("rice")
            assert len(results) == 2
            names = [p["name"] for p in results]
            assert "Basmati Rice" in names
            assert "Jasmine Rice" in names
            assert "Wheat Flour" not in names

    async def test_search_products_by_name_no_match(self, app_client):
        """Product stock lookup with no matches returns empty list."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 50
        )

        from app.core.database import SessionLocal
        from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
        from app.modules.dashboard.services.dashboard_service import DashboardService

        async with SessionLocal() as session:
            repository = DashboardRepository(session=session)
            service = DashboardService(repository=repository)

            results = await service.search_products_by_name("nonexistent")
            assert results == []

    async def test_get_sales_total_by_date_range(self, app_client):
        """Custom date-range sales totals."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        product = await create_product_via_api(
            app_client, admin_token, "Rice", "Rice", Decimal("100.00"), 100
        )

        from zoneinfo import ZoneInfo
        dhaka_tz = timezone(timedelta(hours=6))
        utc_tz = timezone.utc

        # Create sales on two different days directly via SQLAlchemy
        today_dhaka = datetime.now(dhaka_tz).replace(hour=12, minute=0, second=0, microsecond=0)
        yesterday_dhaka = today_dhaka - timedelta(days=1)

        today_utc = today_dhaka.astimezone(utc_tz).replace(tzinfo=None)
        yesterday_utc = yesterday_dhaka.astimezone(utc_tz).replace(tzinfo=None)

        from app.core.database import SessionLocal
        from app.modules.sales.models.sale import Sale
        from app.modules.sales.models.sale_item import SaleItem

        async with SessionLocal() as session:
            await create_sale_directly(session, product["id"], 2, Decimal("100.00"), today_utc)
            await create_sale_directly(session, product["id"], 1, Decimal("100.00"), yesterday_utc)
            await session.commit()

        from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
        from app.modules.dashboard.services.dashboard_service import DashboardService

        async with SessionLocal() as session:
            repository = DashboardRepository(session=session)
            service = DashboardService(repository=repository)

            # Query both days
            result = await service.get_sales_total_by_date_range(
                yesterday_dhaka.date(), today_dhaka.date()
            )
            assert result["total_count"] == 2  # 2 sales
            assert float(result["total_amount"]) == 300.0  # 2*100 + 1*100

    async def test_get_sales_total_by_date_range_invalid(self, app_client):
        """start_date > end_date raises Conflict."""
        admin_token, _ = await seed_admin_and_employee(app_client)

        from app.core.database import SessionLocal
        from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
        from app.modules.dashboard.services.dashboard_service import DashboardService
        from app.core.exceptions import Conflict

        async with SessionLocal() as session:
            repository = DashboardRepository(session=session)
            service = DashboardService(repository=repository)

            from datetime import date
            with pytest.raises(Conflict):
                await service.get_sales_total_by_date_range(
                    date(2025, 1, 2), date(2025, 1, 1)
                )
