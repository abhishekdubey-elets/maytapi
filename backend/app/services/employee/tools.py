"""AI employee toolset: an explicit whitelist of thin adapters over existing OpenMaytapi services.

Every tool declares ``required_permissions`` copied from the equivalent REST route; the shared executor checks
them against the acting user's permissions on every call. Business logic stays in the existing services.
"""

from __future__ import annotations

from app.db.uow import UnitOfWork
from app.models.employee import EmployeeSettings
from app.services.agent.tools.base import Tool
from app.services.agent.tools.builtin import (
    CalculatorTool,
    CurrentDateTimeTool,
    KnowledgeSearchTool,
    ReadDocumentTool,
)
from app.services.agent.tools.registry import Toolset

# Company knowledge (existing RAG) + utilities, then the product tools (services/employee/product_tools.py).
BASE_TOOLS: list[Tool] = [KnowledgeSearchTool(), ReadDocumentTool(), CalculatorTool(), CurrentDateTimeTool()]


def employee_tools() -> list[Tool]:
    from app.services.employee.product_tools import PRODUCT_TOOLS

    return [*BASE_TOOLS, *PRODUCT_TOOLS]


async def build_employee_toolset(uow: UnitOfWork, org_settings: EmployeeSettings | None) -> Toolset:
    allow = set(org_settings.allowed_tools) if org_settings and org_settings.allowed_tools is not None else None
    return Toolset({t.name: t for t in employee_tools() if allow is None or t.name in allow})
