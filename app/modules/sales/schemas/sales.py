"""Pydantic schemas for sales.

These schemas define request and response bodies for sale endpoints.
"""

from datetime import datetime
from decimal import Decimal
from typing import List

from pydantic import BaseModel, ConfigDict, Field


class SaleItemCreate(BaseModel):
    """Request schema for one item in a sale."""

    product_id: int = Field(..., gt=0, description="Product ID (must be positive)")
    quantity: int = Field(
        ..., gt=0, description="Quantity (must be positive whole units)"
    )


class SaleCreate(BaseModel):
    """Request schema for creating a sale."""

    items: List[SaleItemCreate] = Field(
        ..., min_length=1, description="At least one sale item"
    )
    notes: str | None = Field(None, max_length=500, description="Optional notes")


class SaleItemResponse(BaseModel):
    """Response schema for a sale line item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class SaleResponse(BaseModel):
    """Response schema for a sale with its items."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    total_amount: Decimal
    sale_date: datetime
    created_by: int
    notes: str | None
    created_at: datetime
    items: List[SaleItemResponse]


class SaleListResponse(BaseModel):
    """Paginated sale list response with metadata."""

    items: List[SaleResponse]
    total: int
    page: int
    page_size: int


class StockIncreaseCreate(BaseModel):
    """Request schema for increasing stock."""

    product_id: int = Field(..., gt=0, description="Product ID (must be positive)")
    quantity: int = Field(
        ..., gt=0, description="Quantity to add (must be positive whole units)"
    )


class StockIncreaseResponse(BaseModel):
    """Response schema for stock increase."""

    product_id: int
    product_name: str
    previous_quantity: int
    added_quantity: int
    new_quantity: int
