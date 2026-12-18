"""Stock increase repository — database queries for stock adjustments.

All SQLAlchemy queries related to stock adjustments live here.
Controllers and services never contain raw database queries.
"""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.products.models.product import Product


class StockRepository:
    """Repository for stock-related database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_product_for_update(self, product_id: int) -> Product | None:
        """Lock a product row for update during stock increase.

        Uses SELECT ... FOR UPDATE to prevent concurrent stock increases
        from causing lost updates.
        """
        result = await self.session.execute(
            select(Product)
            .where(Product.id == product_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def get_product_by_id(self, product_id: int) -> Product | None:
        """Find a product by ID."""
        result = await self.session.execute(
            select(Product).where(Product.id == product_id)
        )
        return result.scalar_one_or_none()
