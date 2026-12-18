"""Stock increase service — business logic for stock adjustments.

Handles stock increase with atomic transaction and row locking.
"""

from app.core.exceptions import Conflict, NotFound
from app.modules.sales.schemas.sales import StockIncreaseCreate, StockIncreaseResponse
from app.modules.stock_increase.repositories.stock_repository import StockRepository


class StockService:
    """Stock increase business logic."""

    def __init__(self, repository: StockRepository):
        self.repository = repository

    async def increase_stock(
        self,
        data: StockIncreaseCreate,
    ) -> StockIncreaseResponse:
        """Increase product stock atomically.

        Business rules:
        - Product must exist (404 if not)
        - Quantity must be positive (validated by schema)
        - Stock increase is done with row locking to prevent concurrent
          stock increases from causing lost updates

        Returns the updated stock information.
        """
        # Lock the product row for update
        product = await self.repository.lock_product_for_update(
            product_id=data.product_id
        )

        if product is None:
            raise NotFound(
                message=f"Product with ID {data.product_id} not found"
            )

        previous_quantity = product.available_quantity
        product.available_quantity += data.quantity

        return StockIncreaseResponse(
            product_id=product.id,
            product_name=product.name,
            previous_quantity=previous_quantity,
            added_quantity=data.quantity,
            new_quantity=product.available_quantity,
        )
