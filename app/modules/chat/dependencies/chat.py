"""Chat dependencies — dependency injection for the chat module.

Provides the LLM client, tool registry, and chat service as FastAPI
dependencies.
"""

from fastapi import Depends

from app.core.config import settings
from app.core.database import AsyncSession, get_db
from app.integrations.llm.client import GroqClient, LLMClient
from app.integrations.llm.tools import build_tool_registry
from app.modules.chat.services.chat_service import ChatService
from app.modules.dashboard.repositories.dashboard_repository import DashboardRepository
from app.modules.dashboard.services.dashboard_service import DashboardService
from app.modules.products.repositories.product_repository import ProductRepository
from app.modules.products.services.product_service import ProductService
from app.modules.sales.repositories.sale_repository import SaleRepository
from app.modules.sales.services.sale_service import SaleService


def get_llm_client() -> LLMClient:
    """Create and return an LLM client instance.

    Currently uses Groq. In tests, this dependency can be overridden
    with a mock/fake client.
    """
    return GroqClient(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        base_url=settings.groq_base_url,
    )


def get_product_service(db: AsyncSession = Depends(get_db)) -> ProductService:
    """Create a ProductService with an active database session."""
    return ProductService(repository=ProductRepository(session=db))


def get_sale_service(db: AsyncSession = Depends(get_db)) -> SaleService:
    """Create a SaleService with an active database session."""
    return SaleService(repository=SaleRepository(session=db))


def get_dashboard_service(
    db: AsyncSession = Depends(get_db),
) -> DashboardService:
    """Create a DashboardService with an active database session."""
    return DashboardService(repository=DashboardRepository(session=db))


def get_tool_registry(
    product_service: ProductService = Depends(get_product_service),
    sale_service: SaleService = Depends(get_sale_service),
    dashboard_service: DashboardService = Depends(get_dashboard_service),
):
    """Build and return a tool registry with all tools wired to services."""
    from app.integrations.llm.tools import build_tool_registry

    return build_tool_registry(
        product_service=product_service,
        sale_service=sale_service,
        dashboard_service=dashboard_service,
    )


def get_chat_service(
    llm_client: LLMClient = Depends(get_llm_client),
    tool_registry=Depends(get_tool_registry),
) -> ChatService:
    """Create a ChatService with the given LLM client and tool registry."""
    return ChatService(llm_client=llm_client, tool_registry=tool_registry)