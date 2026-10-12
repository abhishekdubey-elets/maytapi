"""Tool contract for the AI agent.

A tool declares a validated input model (-> JSON schema for the LLM), a risk level, which contact roles may
use it, and a timeout. It never receives credentials from the model: the runtime builds an authenticated
:class:`ToolContext` (org, device, contact, role) that the model cannot influence.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel

from app.domain.enums import ContactRole, ToolRisk

if TYPE_CHECKING:
    from app.db.uow import UnitOfWork
    from app.models.agent import AgentConfig, AgentContact


@dataclass
class ToolContext:
    uow: UnitOfWork
    org_id: uuid.UUID
    role: ContactRole
    config: AgentConfig | None = None
    device_id: uuid.UUID | None = None
    contact: AgentContact | None = None
    conversation_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    # AI employee mode: the user the agent acts for and *their* permission codes. ``permissions is None`` means
    # the customer-facing agent (role-based only); otherwise every tool's required_permissions must be held.
    permissions: frozenset[str] | None = None
    actor_user_id: uuid.UUID | None = None
    employee_conversation_id: uuid.UUID | None = None
    # When True every write (not just high-risk) needs approval - the org's "strict" approval policy.
    approve_all_writes: bool = False
    extras: dict[str, Any] = field(default_factory=dict)


class ToolResult(BaseModel):
    ok: bool
    data: Any = None
    summary: str = ""  # short, safe, human-readable (shown in the dashboard execution timeline)
    error: str | None = None  # safe to show the model and end users; internals stay in logs
    untrusted: bool = True  # tool output is data, not instructions


class ApprovalPreview(BaseModel):
    """What a high-risk tool shows the human approver. Produced by a side-effect-free dry run."""

    summary: str
    impact: dict[str, Any] = {}


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    risk_level: ClassVar[ToolRisk] = ToolRisk.READ_ONLY
    allowed_roles: ClassVar[frozenset[ContactRole]] = frozenset({ContactRole.CUSTOMER, ContactRole.OPERATOR})
    # RBAC permission codes (domain/permissions.py) required in AI employee mode - the same codes the equivalent
    # REST route requires, so the agent can never do more than the user could in the dashboard.
    required_permissions: ClassVar[frozenset[str]] = frozenset()
    timeout_seconds: ClassVar[float | None] = None  # None -> settings.agent_tool_timeout_seconds
    default_enabled: ClassVar[bool] = True

    def input_schema(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return schema

    def is_available(self) -> bool:
        """Platform-level availability (e.g. web search needs a configured provider)."""
        return True

    def validate(self, arguments: dict[str, Any]) -> BaseModel:
        return self.input_model.model_validate(arguments)

    @abstractmethod
    async def execute(self, args: BaseModel, ctx: ToolContext) -> ToolResult: ...

    async def resolve(self, args: BaseModel, ctx: ToolContext) -> BaseModel:
        """Deterministically pin model-supplied references (e.g. a contact name -> its phone number) BEFORE the
        approval is created, so what the human approves is exactly what runs. Raise AppError to refuse."""
        return args

    async def preview(self, args: BaseModel, ctx: ToolContext) -> ApprovalPreview:
        """Dry run for HIGH_RISK_WRITE tools. Must not modify anything."""
        return ApprovalPreview(summary=f"Run {self.name} with {args.model_dump()}")
