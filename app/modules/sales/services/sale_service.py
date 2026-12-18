"""Sale service — business logic for sales.

Handles sale creation with atomic transaction and row locking to prevent
overselling during concurrent sales.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from app.core.exceptions import Conflict, NotFound
from app.modules.products.models.product import Product
from app.modules.sales.repositories.sale_repository import SaleRepository
from app.modules.sales.schemas.sales import SaleCreate, SaleResponse


class SaleService:
    """Sale business logic."""

    def __init__(self, repository: SaleRepository):
        self.repository = repository

    async def create_sale(
        self,
        data: SaleCreate,
        created_by: int,
    ) -> SaleResponse:
        """Create a sale with atomic transaction and row locking.

        Business rules:
        - All products must exist (404 if not)
        - All quantities must be positive (validated by schema)
        - No duplicate product IDs in one request (409)
        - Sufficient stock for each product (409 if not)
        - Stock is decreased atomically
        - All changes roll back if any step fails

        Row locking: We lock product rows with SELECT ... FOR UPDATE inside
        the transaction so concurrent sales cannot oversell the same product.
        """
        # Check for duplicate product IDs in the request
        product_ids = [item.product_id for item in data.items]
        if len(product_ids) != len(set(product_ids)):
            raise Conflict(message="Duplicate product IDs in one sale are not allowed")

        # Lock product rows for update - prevents concurrent sales from
        # overselling the same product
        products = await self.repository.lock_products_for_update(product_ids)

        # Build a lookup by product ID for validation
        product_map: dict[int, Product] = {p.id: p for p in products}

        # Validate all products exist and have sufficient stock
        items_data: list[dict] = []
        total_amount = Decimal("0")

        for item in data.items:
            product = product_map.get(item.product_id)
            if product is None:
                raise NotFound(message=f"Product with ID {item.product_id} not found")

            if product.available_quantity < item.quantity:
                raise Conflict(
                    message=(
                        f"Insufficient stock for '{product.name}'. "
                        f"Available: {product.available_quantity}, "
                        f"requested: {item.quantity}"
                    )
                )

            # Calculate line total using current selling price
            unit_price = product.selling_price
            line_total = unit_price * item.quantity
            total_amount += line_total

            items_data.append(
                {
                    "product_id": item.product_id,
                    "quantity": item.quantity,
                    "unit_price": unit_price,
                    "line_total": line_total,
                }
            )

            # Decrease stock
            product.available_quantity -= item.quantity

        # Create the sale with all items (inside the transaction)
        sale = await self.repository.create_sale(
            total_amount=total_amount,
            sale_date=datetime.now(timezone.utc).replace(tzinfo=None),
            created_by=created_by,
            notes=data.notes,
            items=items_data,
        )

        return SaleResponse.model_validate(sale)

    async def get_sales(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SaleResponse], int]:
        """Get paginated sales with optional date-range filtering.

        Date boundaries are inclusive: a sale on exactly start_date or end_date
        will be included in the results.

        Returns pagination metadata (total, page, page_size) alongside items.
        """
        if start_date and end_date and start_date > end_date:
            raise Conflict(
                message="start_date must be on or before end_date"
            )

        sales, total = await self.repository.get_sales(
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
        )

        return (
            [SaleResponse.model_validate(s) for s in sales],
            total,
        )

    async def get_sale_by_id(self, sale_id: int) -> SaleResponse:
        """Get a single sale by ID with its items.

        Raises NotFound if the sale does not exist.
        """
        sale = await self.repository.get_sale_by_id(sale_id)
        if sale is None:
            raise NotFound(message=f"Sale with ID {sale_id} not found")

        return SaleResponse.model_validate(sale)
