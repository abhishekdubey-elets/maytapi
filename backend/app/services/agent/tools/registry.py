"""Per-run toolset resolution: built-ins + the org's HTTP tools, filtered by config and caller role."""

from __future__ import annotations

import uuid

from app.db.uow import UnitOfWork
from app.domain.enums import ContactRole, ToolRisk
from app.infra.llm.base import ToolSpec
from app.models.agent import AgentConfig
from app.services.agent.tools.base import Tool
from app.services.agent.tools.builtin import BUILTIN_TOOLS
from app.services.agent.tools.http_tool import HttpTool

BUILTIN_BY_NAME: dict[str, Tool] = {t.name: t for t in BUILTIN_TOOLS}


class Toolset:
    def __init__(self, tools: dict[str, Tool]) -> None:
        self._tools = tools

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs_for(self, role: ContactRole) -> list[ToolSpec]:
        specs: list[ToolSpec] = []
        for tool in self._tools.values():
            if role not in tool.allowed_roles:
                continue
            desc = tool.description
            if tool.risk_level is ToolRisk.HIGH_RISK_WRITE:
                desc += (
                    " (High-risk: calling it creates an approval request for the business team;"
                    " it does not run immediately.)"
                )
            specs.append(ToolSpec(name=tool.name, description=desc, input_schema=tool.input_schema()))
        return specs


async def build_toolset(uow: UnitOfWork, org_id: uuid.UUID, config: AgentConfig | None) -> Toolset:
    """Tools this org's agent may use. ``config.enabled_tools`` (if set) is an explicit allowlist."""
    allow = set(config.enabled_tools) if config is not None and config.enabled_tools is not None else None
    tools: dict[str, Tool] = {}
    for tool in BUILTIN_TOOLS:
        if not tool.is_available():
            continue
        if (allow is None and tool.default_enabled) or (allow is not None and tool.name in allow):
            tools[tool.name] = tool
    for row in await uow.agent_http_tools.list_for_org(org_id, only_enabled=True):
        if allow is None or row.name in allow:
            tools.setdefault(row.name, HttpTool(row))  # built-in names cannot be shadowed
    return Toolset(tools)
