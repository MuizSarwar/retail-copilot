"""Dashboard service module.

Exports DashboardService for use by REST endpoints, AI tools (Part 13),
and MCP tools (Part 16).
"""

from app.modules.dashboard.services.dashboard_service import DashboardService

__all__ = ["DashboardService"]
