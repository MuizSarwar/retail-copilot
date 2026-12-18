"""Dashboard service — business logic for dashboard statistics.

Handles reporting queries with Asia/Dhaka timezone awareness.
All database access goes through the repository layer.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.exceptions import Conflict, NotFound
from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
from app.modules.dashboard.schemas.dashboard import (
    DailySaleResponse,
    DashboardStatsResponse,
    LowStockProductResponse,
    SalesChartResponse,
)
from app.modules.products.models.product import Product
from app.modules.sales.models.sale import Sale
from sqlalchemy import select

# Dhaka timezone (UTC+6). Bangladesh does not observe DST, so a fixed
# offset is safe and avoids dependency on system timezone data.
DHAKA_TZ = timezone(timedelta(hours=6))
UTC_TZ = timezone.utc


class DashboardService:
    """Dashboard business logic."""

    def __init__(self, repository):
        self.repository = repository

    def _get_dhaka_today_range(self) -> tuple[datetime, datetime]:
        """Get start and end of today in Asia/Dhaka as naive UTC datetimes.

        Returns a tuple of (start_of_today_utc_naive, end_of_today_utc_naive).
        These are naive UTC datetimes suitable for comparison with the
        sale_date column (which stores naive UTC datetimes).

        Uses half-open interval: [start, end).
        """
        now_dhaka = datetime.now(DHAKA_TZ)
        today_start_dhaka = now_dhaka.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_end_dhaka = today_start_dhaka + timedelta(days=1)

        # Convert to UTC naive for database comparison
        today_start_utc = today_start_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)
        today_end_utc = today_end_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)

        return today_start_utc, today_end_utc

    def _get_dhaka_this_month_range(self) -> tuple[datetime, datetime]:
        """Get start and end of current month in Asia/Dhaka as naive UTC datetimes.

        Returns (start_of_month_utc_naive, end_of_month_utc_naive).
        Uses half-open interval: [start, end).
        """
        now_dhaka = datetime.now(DHAKA_TZ)
        month_start_dhaka = now_dhaka.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        # First day of next month
        if month_start_dhaka.month == 12:
            month_end_dhaka = month_start_dhaka.replace(
                year=month_start_dhaka.year + 1, month=1
            )
        else:
            month_end_dhaka = month_start_dhaka.replace(
                month=month_start_dhaka.month + 1
            )

        month_start_utc = month_start_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)
        month_end_utc = month_end_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)

        return month_start_utc, month_end_utc

    def _get_last_7_days_range(self) -> tuple[datetime, datetime]:
        """Get start of 7 days ago and end of today in Asia/Dhaka as naive UTC datetimes.

        Returns (start_utc_naive, end_utc_naive).
        Uses half-open interval: [start, end).
        """
        now_dhaka = datetime.now(DHAKA_TZ)
        today_start_dhaka = now_dhaka.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # 6 days before today = 7 days total including today
        seven_days_ago_dhaka = today_start_dhaka - timedelta(days=6)
        today_end_dhaka = today_start_dhaka + timedelta(days=1)

        start_utc = seven_days_ago_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)
        end_utc = today_end_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)

        return start_utc, end_utc

    def _to_dhaka_date(self, utc_naive) -> date:
        """Convert a naive UTC datetime (or date) to a Dhaka local date."""
        if isinstance(utc_naive, date) and not isinstance(utc_naive, datetime):
            # Already a date object
            return utc_naive
        utc_aware = utc_naive.replace(tzinfo=UTC_TZ)
        dhaka_dt = utc_aware.astimezone(DHAKA_TZ)
        return dhaka_dt.date()

    async def get_dashboard_stats(self) -> DashboardStatsResponse:
        """Get overall dashboard statistics.

        Returns total products, today's sales, this month's sales,
        and stock summary.
        """
        total_products = await self.repository.get_total_products()
        total_available_stock = await self.repository.get_total_available_stock()
        low_stock_count = await self.repository.get_low_stock_count()

        # Today's sales (Asia/Dhaka)
        today_start_utc, today_end_utc = self._get_dhaka_today_range()
        today_count, today_amount = await self.repository.get_sales_today(
            today_start_utc, today_end_utc
        )

        # This month's sales (Asia/Dhaka)
        month_start_utc, month_end_utc = self._get_dhaka_this_month_range()
        month_count, month_amount = await self.repository.get_sales_in_range(
            month_start_utc, month_end_utc
        )

        return DashboardStatsResponse(
            total_products=total_products,
            today_sales_count=today_count,
            today_sales_amount=today_amount,
            this_month_sales_count=month_count,
            this_month_sales_amount=month_amount,
            total_available_stock=total_available_stock,
            low_stock_product_count=low_stock_count,
        )

    async def get_low_stock_products(self) -> list[LowStockProductResponse]:
        """Get products where available_quantity <= min_stock_level."""
        products = await self.repository.get_low_stock_products()
        return [
            LowStockProductResponse(
                id=p.id,
                name=p.name,
                available_quantity=p.available_quantity,
                min_stock_level=p.min_stock_level,
            )
            for p in products
        ]

    async def get_daily_sales_last_7_days(self) -> SalesChartResponse:
        """Get daily sales totals for the last 7 Asia/Dhaka calendar days.

        Includes days with zero sales. Results are in chronological order.
        """
        start_utc, end_utc = self._get_last_7_days_range()

        # Get all sales in the range
        daily_data = await self.repository.get_daily_sales_last_7_days(
            start_utc, end_utc
        )

        # Build a lookup by Dhaka date
        sales_by_date: dict[date, dict] = {}
        for row in daily_data:
            dhaka_date = self._to_dhaka_date(row["sale_date"])
            sales_by_date[dhaka_date] = {
                "sales_count": row["sales_count"],
                "sales_amount": row["sales_amount"],
            }

        # Generate all 7 days
        now_dhaka = datetime.now(DHAKA_TZ)
        today_dhaka = now_dhaka.date()
        daily_sales = []

        for i in range(6, -1, -1):
            target_date = today_dhaka - timedelta(days=i)
            day_data = sales_by_date.get(
                target_date,
                {"sales_count": 0, "sales_amount": Decimal("0")},
            )
            daily_sales.append(
                DailySaleResponse(
                    date=target_date,
                    sales_count=day_data["sales_count"],
                    sales_amount=day_data["sales_amount"],
                )
            )

        return SalesChartResponse(daily_sales=daily_sales)

    async def search_products_by_name(self, search_term: str) -> list[dict]:
        """Search products by name and return their available stock information.

        Search is case-insensitive and matches substrings. Returns all matching
        products so callers can handle zero, one, or multiple matches explicitly.

        Args:
            search_term: Text to search for in product names.

        Returns list of dicts with keys: id, name, available_quantity,
        min_stock_level, is_low_stock.
        """
        result = await self.repository.session.execute(
            select(Product)
            .where(Product.name.ilike(f"%{search_term.strip()}%"))
            .order_by(Product.name)
        )
        products = result.scalars().all()

        return [
            {
                "id": p.id,
                "name": p.name,
                "available_quantity": p.available_quantity,
                "min_stock_level": p.min_stock_level,
                "is_low_stock": p.available_quantity <= p.min_stock_level,
            }
            for p in products
        ]

    async def get_sales_total_by_date_range(
        self, start_date: date | None = None, end_date: date | None = None
    ) -> dict:
        """Return total sales amount and number of sales within a date range.

        Args:
            start_date: Start date (inclusive) in local date terms.
            end_date: End date (inclusive) in local date terms.

        Returns dict with keys: total_amount (Decimal), total_count (int).
        Uses Asia/Dhaka timezone for date interpretation.

        Raises Conflict if start_date > end_date.
        """
        now_dhaka = datetime.now(DHAKA_TZ)

        if start_date is None:
            start_date = now_dhaka.date()
        if end_date is None:
            end_date = now_dhaka.date()

        if start_date > end_date:
            raise Conflict(
                message="start_date must be on or before end_date"
            )

        # Convert local dates to UTC naive datetimes for querying
        start_dhaka = datetime(
            start_date.year, start_date.month, start_date.day,
            tzinfo=DHAKA_TZ,
        )
        end_dhaka = datetime(
            end_date.year, end_date.month, end_date.day,
            tzinfo=DHAKA_TZ,
        ) + timedelta(days=1)  # Make end exclusive

        start_utc = start_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)
        end_utc = end_dhaka.astimezone(UTC_TZ).replace(tzinfo=None)

        count, total = await self.repository.get_sales_in_range(start_utc, end_utc)

        return {
            "total_amount": total,
            "total_count": count,
        }
