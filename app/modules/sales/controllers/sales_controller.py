"""Sale controller — HTTP layer for sale endpoints.

Controllers only handle HTTP concerns: parse requests, call services,
return responses. No database queries, no business logic.

Route ordering matters: /sales is defined before /sales/{sale_id}
to prevent FastAPI from matching "{sale_id}" as a literal.
"""

from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query, status

from app.core.database import AsyncSession, get_db
from app.modules.auth.dependencies.auth import get_current_user, require_admin
from app.modules.auth.models.user import User
from app.modules.sales.repositories.sale_repository import SaleRepository
from app.modules.sales.schemas.sales import SaleCreate, SaleListResponse, SaleResponse
from app.modules.sales.services.sale_service import SaleService

router = APIRouter()


def get_sale_repository(db: AsyncSession = Depends(get_db)) -> SaleRepository:
    """Create a SaleRepository with an active database session."""
    return SaleRepository(session=db)


def get_sale_service(
    repository: SaleRepository = Depends(get_sale_repository),
) -> SaleService:
    """Create a SaleService with the given repository."""
    return SaleService(repository=repository)


@router.post(
    "",
    response_model=SaleResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["sales"],
)
async def create_sale(
    data: SaleCreate,
    service: SaleService = Depends(get_sale_service),
    _admin: User = Depends(require_admin()),
) -> SaleResponse:
    """Record a new sale. Admin-only.

    Decreases stock atomically with row locking to prevent overselling.
    """
    return await service.create_sale(data=data, created_by=_admin.id)


@router.get(
    "",
    response_model=SaleListResponse,
    tags=["sales"],
)
async def list_sales(
    start_date: Optional[datetime] = Query(
        None, description="Filter sales from this date/time (ISO format, inclusive)"
    ),
    end_date: Optional[datetime] = Query(
        None, description="Filter sales until this date/time (ISO format, inclusive)"
    ),
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    service: SaleService = Depends(get_sale_service),
    _user: User = Depends(get_current_user),
) -> SaleListResponse:
    """List past sales with optional date-range filtering.
    Accessible to both employees and admins.

    Date boundaries are inclusive: a sale on exactly start_date or end_date
    will be included in the results.
    """
    sales, total = await service.get_sales(
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return SaleListResponse(
        items=sales,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{sale_id}",
    response_model=SaleResponse,
    tags=["sales"],
)
async def get_sale(
    sale_id: int,
    service: SaleService = Depends(get_sale_service),
    _user: User = Depends(get_current_user),
) -> SaleResponse:
    """Get one sale with its items.
    Accessible to both employees and admins."""
    return await service.get_sale_by_id(sale_id)
