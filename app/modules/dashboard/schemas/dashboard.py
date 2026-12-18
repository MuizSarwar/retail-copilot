"""Pydantic schemas for dashboard endpoints.

These schemas define response bodies for dashboard API endpoints.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import List

from pydantic import BaseModel, ConfigDict


class DashboardStatsResponse(BaseModel):
    """Response schema for dashboard statistics."""

    total_products: int
    today_sales_count: int
    today_sales_amount: Decimal
    this_month_sales_count: int
    this_month_sales_amount: Decimal
    total_available_stock: int
    low_stock_product_count: int


class LowStockProductResponse(BaseModel):
    """Response schema for a low-stock product."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    available_quantity: int
    min_stock_level: int


class DailySaleResponse(BaseModel):
    """Response schema for a single day's sales."""

    date: date
    sales_count: int
    sales_amount: Decimal


class SalesChartResponse(BaseModel):
    """Response schema for the last seven days' sales chart."""

    daily_sales: List[DailySaleResponse]
