"""Dashboard repository — database queries for dashboard statistics.

All SQLAlchemy queries related to dashboard statistics live here.
Controllers and services never contain raw database queries.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.products.models.product import Product
from app.modules.sales.models.sale import Sale


class DashboardRepository:
    """Repository for dashboard-related database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_total_products(self) -> int:
        """Return the total number of products."""
        result = await self.session.execute(select(func.count(Product.id)))
        return result.scalar_one()

    async def get_total_available_stock(self) -> int:
        """Return the total available quantity across all products."""
        result = await self.session.execute(
            select(func.coalesce(func.sum(Product.available_quantity), 0))
        )
        return int(result.scalar_one())

    async def get_low_stock_products(self) -> list[Product]:
        """Return products where available_quantity <= min_stock_level."""
        result = await self.session.execute(
            select(Product)
            .where(Product.available_quantity <= Product.min_stock_level)
            .order_by(Product.name)
        )
        return list(result.scalars().all())

    async def get_low_stock_count(self) -> int:
        """Return the number of low-stock products."""
        result = await self.session.execute(
            select(func.count(Product.id)).where(
                Product.available_quantity <= Product.min_stock_level
            )
        )
        return int(result.scalar_one())

    async def get_sales_today(
        self, start_date_utc: datetime, end_date_utc: datetime
    ) -> tuple[int, Decimal]:
        """Return count and total amount of sales within a date range (half-open).

        Args:
            start_date_utc: Start of range (inclusive), naive UTC datetime.
            end_date_utc: End of range (exclusive), naive UTC datetime.
        """
        result = await self.session.execute(
            select(
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.total_amount), 0),
            ).where(
                Sale.sale_date >= start_date_utc,
                Sale.sale_date < end_date_utc,
            )
        )
        row = result.one()
        return int(row[0]), Decimal(str(row[1]))

    async def get_sales_in_range(
        self, start_date_utc: datetime, end_date_utc: datetime
    ) -> tuple[int, Decimal]:
        """Return count and total amount of sales within a date range (half-open).

        Args:
            start_date_utc: Start of range (inclusive), naive UTC datetime.
            end_date_utc: End of range (exclusive), naive UTC datetime.
        """
        result = await self.session.execute(
            select(
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.total_amount), 0),
            ).where(
                Sale.sale_date >= start_date_utc,
                Sale.sale_date < end_date_utc,
            )
        )
        row = result.one()
        return int(row[0]), Decimal(str(row[1]))

    async def get_daily_sales_last_7_days(
        self, start_date_utc: datetime, end_date_utc: datetime
    ) -> list[dict]:
        """Return daily sales totals for each day in a date range.

        Args:
            start_date_utc: Start of range (inclusive), naive UTC datetime.
            end_date_utc: End of range (exclusive), naive UTC datetime.

        Returns list of dicts with keys: sale_date (date), sales_count (int),
        sales_amount (Decimal). Results ordered chronologically.
        """
        result = await self.session.execute(
            select(
                cast(Sale.sale_date, Date).label("sale_date"),
                func.count(Sale.id).label("sales_count"),
                func.coalesce(func.sum(Sale.total_amount), 0).label("sales_amount"),
            )
            .where(
                Sale.sale_date >= start_date_utc,
                Sale.sale_date < end_date_utc,
            )
            .group_by(cast(Sale.sale_date, Date))
            .order_by(cast(Sale.sale_date, Date).asc())
        )
        rows = result.all()
        return [
            {
                "sale_date": row.sale_date,
                "sales_count": int(row.sales_count),
                "sales_amount": Decimal(str(row.sales_amount)),
            }
            for row in rows
        ]
