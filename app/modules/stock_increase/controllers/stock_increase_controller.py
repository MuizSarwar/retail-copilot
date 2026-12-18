"""Stock increase controller — HTTP layer for stock increase endpoint.

Controllers only handle HTTP concerns: parse requests, call services,
return responses. No database queries, no business logic.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.database import AsyncSession, get_db
from app.modules.auth.dependencies.auth import get_current_user, require_admin
from app.modules.auth.models.user import User
from app.modules.sales.schemas.sales import StockIncreaseCreate, StockIncreaseResponse
from app.modules.stock_increase.repositories.stock_repository import StockRepository
from app.modules.stock_increase.services.stock_increase_service import StockService

router = APIRouter()


def get_stock_repository(db: AsyncSession = Depends(get_db)) -> StockRepository:
    """Create a StockRepository with an active database session."""
    return StockRepository(session=db)


def get_stock_service(
    repository: StockRepository = Depends(get_stock_repository),
) -> StockService:
    """Create a StockService with the given repository."""
    return StockService(repository=repository)


@router.post(
    "",
    response_model=StockIncreaseResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["stock-increase"],
)
async def increase_stock(
    data: StockIncreaseCreate,
    service: StockService = Depends(get_stock_service),
    _admin: User = Depends(require_admin()),
) -> StockIncreaseResponse:
    """Manually increase product stock. Admin-only.

    Uses row locking to prevent concurrent stock increases from causing
    lost updates.
    """
    return await service.increase_stock(data=data)
