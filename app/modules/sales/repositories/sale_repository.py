"""Sale repository — database queries for sales and sale items.

All SQLAlchemy queries related to sales live here.
Controllers and services never contain raw database queries.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.products.models.product import Product
from app.modules.sales.models.sale import Sale
from app.modules.sales.models.sale_item import SaleItem


class SaleRepository:
    """Repository for sale-related database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_products_for_update(self, product_ids: list[int]) -> list[Product]:
        """Lock product rows for update to prevent overselling during concurrent sales.

        Uses SELECT ... FOR UPDATE so that when two sales try to buy the same
        product simultaneously, the second sale waits until the first sale's
        transaction commits or rolls back before proceeding. This prevents
        negative stock (overselling).
        """
        result = await self.session.execute(
            select(Product)
            .where(Product.id.in_(product_ids))
            .with_for_update()
        )
        return list(result.scalars().all())

    async def create_sale(
        self,
        total_amount: Decimal,
        sale_date: datetime,
        created_by: int,
        notes: str | None,
        items: list[dict],
    ) -> Sale:
        """Create a sale with its items in the database.

        Args:
            total_amount: Total bill amount.
            sale_date: Date/time of the sale.
            created_by: User ID who recorded the sale.
            notes: Optional notes.
            items: List of dicts with product_id, quantity, unit_price, line_total.

        Returns the created Sale with its items loaded.
        """
        sale = Sale(
            total_amount=total_amount,
            sale_date=sale_date,
            created_by=created_by,
            notes=notes,
        )
        self.session.add(sale)
        await self.session.flush()  # Get sale.id before creating items

        for item_data in items:
            sale_item = SaleItem(
                sale_id=sale.id,
                product_id=item_data["product_id"],
                quantity=item_data["quantity"],
                unit_price=item_data["unit_price"],
                line_total=item_data["line_total"],
            )
            self.session.add(sale_item)

        await self.session.flush()
        await self.session.refresh(sale, attribute_names=["items"])
        return sale

    async def get_sales(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Sale], int]:
        """Get paginated sales with optional date-range filtering.

        Returns a tuple of (sales, total_count) so the service can
        build pagination metadata.

        Filters:
        - start_date: only sales on or after this date/time
        - end_date: only sales on or before this date/time
        """
        query = select(Sale).options(selectinload(Sale.items)).order_by(Sale.sale_date.desc())

        # Apply date range filters
        if start_date:
            query = query.where(Sale.sale_date >= start_date)
        if end_date:
            query = query.where(Sale.sale_date <= end_date)

        # Count total matching records before pagination
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Apply pagination
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await self.session.execute(query)
        sales = result.scalars().all()

        return sales, total

    async def get_sale_by_id(self, sale_id: int) -> Optional[Sale]:
        """Find a sale by ID with its items loaded."""
        result = await self.session.execute(
            select(Sale).where(Sale.id == sale_id)
        )
        sale = result.scalar_one_or_none()
        if sale:
            await self.session.refresh(sale, attribute_names=["items"])
        return sale
