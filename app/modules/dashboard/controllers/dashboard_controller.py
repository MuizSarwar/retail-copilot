"""Dashboard controller — HTTP layer for dashboard endpoints.

Controllers only handle HTTP concerns: parse requests, call services,
return responses. No database queries, no business logic.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.database import AsyncSession, get_db
from app.modules.auth.dependencies.auth import get_current_user
from app.modules.auth.models.user import User
from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
from app.modules.dashboard.schemas.dashboard import (
    DashboardStatsResponse,
    LowStockProductResponse,
    SalesChartResponse,
)
from app.modules.dashboard.services.dashboard_service import DashboardService

router = APIRouter()


def get_dashboard_repository(db: AsyncSession = Depends(get_db)) -> DashboardRepository:
    """Create a DashboardRepository with an active database session."""
    return DashboardRepository(session=db)


def get_dashboard_service(
    repository: DashboardRepository = Depends(get_dashboard_repository),
) -> DashboardService:
    """Create a DashboardService with the given repository."""
    return DashboardService(repository=repository)


@router.get(
    "/stats",
    response_model=DashboardStatsResponse,
    tags=["dashboard"],
)
async def get_dashboard_stats(
    service: DashboardService = Depends(get_dashboard_service),
    _user: User = Depends(get_current_user),
) -> DashboardStatsResponse:
    """Get overall dashboard statistics.

    Returns total products, today's sales, this month's sales,
    and stock summary. Accessible to both employees and admins.
    """
    return await service.get_dashboard_stats()


@router.get(
    "/low-stock",
    response_model=list[LowStockProductResponse],
    tags=["dashboard"],
)
async def get_low_stock_products(
    service: DashboardService = Depends(get_dashboard_service),
    _user: User = Depends(get_current_user),
) -> list[LowStockProductResponse]:
    """Get products where available_quantity <= min_stock_level.
    Accessible to both employees and admins.
    """
    return await service.get_low_stock_products()


@router.get(
    "/sales-chart",
    response_model=SalesChartResponse,
    tags=["dashboard"],
)
async def get_sales_chart(
    service: DashboardService = Depends(get_dashboard_service),
    _user: User = Depends(get_current_user),
) -> SalesChartResponse:
    """Get daily sales totals for the last 7 Asia/Dhaka calendar days.
    Accessible to both employees and admins.
    """
    return await service.get_daily_sales_last_7_days()
