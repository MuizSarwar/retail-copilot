"""Tool registry and tool definitions for Retail Copilot.

Defines the database-backed tools available to the LLM assistant.
Each tool has a JSON schema definition and an executor function that
calls existing application services.
"""

from typing import Any, Callable, Dict, List


class ToolDefinition:
    """Definition of a callable tool."""

    def __init__(
        self,
        name: str,
        description: str,
        input_schema: dict,
        executor: Callable,
    ):
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.executor = executor


class ToolRegistry:
    """Registry of available tools.

    Maps tool names to their definitions and executors.
    """

    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        """Register a tool."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        """Get a tool definition by name."""
        return self._tools.get(name)

    def list_tools(self) -> list[dict]:
        """Return list of tool definitions for the LLM."""
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in self._tools.values()
        ]

    async def execute(self, name: str, arguments: dict) -> dict:
        """Execute a tool by name with given arguments.

        Returns a dict with either the tool result or an error key.
        """
        tool = self.get(name)
        if tool is None:
            return {"error": f"Unknown tool: {name}"}
        try:
            return await tool.executor(arguments)
        except Exception as exc:
            return {"error": f"Tool execution failed: {str(exc)}"}


# Tool definitions -------------------------------------------------------------


def _get_product_stock_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="get_product_stock",
        description=(
            "Look up the available stock of a specific product by name. "
            "Use this when a user asks about how much of a product is in stock."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "product_name": {
                    "type": "string",
                    "description": "Name of the product to look up",
                }
            },
            "required": ["product_name"],
        },
        executor=None,  # Set by ToolRegistry setup
    )


def _get_low_stock_products_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="get_low_stock_products",
        description=(
            "Get all products whose available quantity is below their "
            "minimum stock level. Use this when a user asks about "
            "low-stock products or items that need restocking."
        ),
        input_schema={
            "type": "object",
            "properties": {},
            "required": [],
        },
        executor=None,
    )


def _get_sales_total_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="get_sales_total",
        description=(
            "Get total sales amount and number of sales for a time period. "
            "Use this when a user asks about sales totals."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "description": "Time period: 'today', 'this_month', or 'date_range'",
                },
                "start_date": {
                    "type": "string",
                    "description": "Start date in YYYY-MM-DD format (required for date_range)",
                },
                "end_date": {
                    "type": "string",
                    "description": "End date in YYYY-MM-DD format (required for date_range)",
                },
            },
            "required": ["period"],
        },
        executor=None,
    )


def _search_products_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="search_products",
        description=(
            "Search for products by name or category. "
            "Use this when a user asks about specific products."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Text to search for in product names",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category to filter by",
                },
            },
            "required": ["query"],
        },
        executor=None,
    )


# Tool executor ---------------------------------------------------------------


class ToolExecutor:
    """Executes MCP-style tools by calling existing application services.

    All tools are read-only and delegate to existing service layers.
    """

    def __init__(
        self,
        product_service,
        sale_service,
        dashboard_service,
    ):
        self.product_service = product_service
        self.sale_service = sale_service
        self.dashboard_service = dashboard_service

    async def get_product_stock(self, arguments: dict) -> dict:
        """Look up available stock for a product by name."""
        product_name = arguments.get("product_name", "").strip()
        if not product_name:
            return {"error": "product_name is required"}

        result = await self.product_service.get_products(
            search=product_name, page_size=5
        )
        products = result.items

        if not products:
            return {
                "error": f"No product found matching '{product_name}'",
                "product_name": product_name,
            }

        if len(products) > 1:
            return {
                "multiple_matches": True,
                "message": (
                    f"Multiple products match '{product_name}'. "
                    "Please specify which one you mean."
                ),
                "products": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "available_quantity": p.available_quantity,
                        "category": p.category,
                    }
                    for p in products
                ],
            }

        p = products[0]
        return {
            "name": p.name,
            "available_quantity": p.available_quantity,
            "min_stock_level": p.min_stock_level,
            "category": p.category,
        }

    async def get_low_stock_products(self, arguments: dict) -> dict:
        """Get all products below their minimum stock level."""
        products = await self.dashboard_service.get_low_stock_products()
        if not products:
            return {
                "message": "No products are below their minimum stock level.",
                "products": [],
            }
        return {
            "products": [
                {
                    "id": p.id,
                    "name": p.name,
                    "available_quantity": p.available_quantity,
                    "min_stock_level": p.min_stock_level,
                }
                for p in products
            ],
        }

    async def get_sales_total(self, arguments: dict) -> dict:
        """Get total sales amount and count for a time period."""
        period = arguments.get("period", "")
        start_date = arguments.get("start_date")
        end_date = arguments.get("end_date")

        if period not in ("today", "this_month", "date_range"):
            return {
                "error": (
                    "Invalid period. Must be 'today', 'this_month', or 'date_range'."
                )
            }

        if period == "date_range":
            if not start_date or not end_date:
                return {
                    "error": "start_date and end_date are required for date_range period"
                }
            if start_date > end_date:
                return {
                    "error": "start_date must be on or before end_date"
                }

        result = await self.dashboard_service.get_sales_total_by_date_range(
            start_date=start_date,
            end_date=end_date,
        )

        return {
            "period": period,
            "total_amount": float(result["total_amount"]),
            "total_count": result["total_count"],
        }

    async def search_products(self, arguments: dict) -> dict:
        """Search for products by name or category."""
        query = arguments.get("query", "").strip()
        category = arguments.get("category")

        if not query:
            return {"error": "query is required"}

        result = await self.product_service.get_products(
            search=query, category=category, page_size=10
        )
        products = result.items

        if not products:
            return {
                "message": f"No products found matching '{query}'",
                "products": [],
            }

        return {
            "products": [
                {
                    "id": p.id,
                    "name": p.name,
                    "category": p.category,
                    "available_quantity": p.available_quantity,
                    "selling_price": float(p.selling_price),
                }
                for p in products
            ],
        }


def build_tool_registry(
    product_service,
    sale_service,
    dashboard_service,
) -> ToolRegistry:
    """Build and return a tool registry with all tools wired to services."""
    executor = ToolExecutor(
        product_service=product_service,
        sale_service=sale_service,
        dashboard_service=dashboard_service,
    )

    registry = ToolRegistry()

    # Register tools with their executors
    tool_defs = [
        _get_product_stock_tool_definition(),
        _get_low_stock_products_tool_definition(),
        _get_sales_total_tool_definition(),
        _search_products_tool_definition(),
    ]

    for td in tool_defs:
        executor_method = getattr(executor, td.name, None)
        if executor_method is None:
            raise ValueError(f"No executor method found for tool: {td.name}")
        td.executor = executor_method
        registry.register(td)

    return registry