"""AI employee playground: the same agent, tools, permissions and approvals as WhatsApp, from the dashboard.

Authenticated by the user's dashboard session (never an API key). The agent acts as that user with their
current role permissions; tool calls are real. History lives in an ``employee_conversation`` with
``channel="playground"`` so it is persisted, audited and visible like WhatsApp chats.
"""

from __future__ import annotations

import uuid

from app.channels.base import AgentMessage
from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError, RateLimitedError
from app.db.uow import UnitOfWork
from app.domain.enums import AgentConversationStatus, ToolRisk
from app.domain.permissions import ALL_PERMISSIONS
from app.infra.redis import rate_limit
from app.models.employee import EmployeeConversation, EmployeeMessage
from app.models.user import User
from app.services.employee.agent import SEND_TOOLS, EmployeeAgent
from app.services.employee.identity import EmployeePrincipal
from app.services.employee.inbound import get_or_create_settings
from app.services.employee.tools import build_employee_toolset

CHANNEL = "playground"


class EmployeePlayground:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def _principal(self, user: User, org_id: uuid.UUID, permissions: frozenset[str]) -> EmployeePrincipal:
        org = await self.uow.organizations.get(org_id)
        if org is None:
            raise NotFoundError("Organization not found")
        perms = frozenset(ALL_PERMISSIONS) if user.is_superadmin else permissions
        return EmployeePrincipal(
            user=user, organization=org, identity=None, permissions=perms, is_superadmin=user.is_superadmin
        )

    async def _conversation(self, principal: EmployeePrincipal, *, create: bool) -> EmployeeConversation | None:
        conv = await self.uow.employee_conversations.active_for_user(principal.org_id, principal.user.id, CHANNEL)
        if conv is None and create:
            conv = EmployeeConversation(organization_id=principal.org_id, user_id=principal.user.id, channel=CHANNEL)
            self.uow.employee_conversations.add(conv)
            await self.uow.flush()
        return conv

    async def history(self, user: User, org_id: uuid.UUID) -> list[EmployeeMessage]:
        conv = await self.uow.employee_conversations.active_for_user(org_id, user.id, CHANNEL)
        return await self.uow.employee_messages.list_for_conversation(conv.id) if conv else []

    async def reset(self, user: User, org_id: uuid.UUID) -> None:
        conv = await self.uow.employee_conversations.active_for_user(org_id, user.id, CHANNEL)
        if conv is not None:
            conv.status = AgentConversationStatus.ARCHIVED
        await self.uow.commit()

    async def send(self, user: User, org_id: uuid.UUID, permissions: frozenset[str], text: str) -> dict:
        try:
            allowed, _, retry = await rate_limit(f"employee:user:{user.id}", settings.employee_rate_limit_per_min)
        except Exception:
            allowed, retry = True, 0
        if not allowed:
            raise RateLimitedError(f"Too many messages - try again in {retry}s", code="rate_limited")
        principal = await self._principal(user, org_id, permissions)
        org_settings = await get_or_create_settings(self.uow, org_id)
        conv = await self._conversation(principal, create=True)
        assert conv is not None
        user_row = EmployeeMessage(
            organization_id=org_id,
            conversation_id=conv.id,
            user_id=user.id,
            channel=CHANNEL,
            role="user",
            content=text,
            delivery_status="received",
        )
        self.uow.employee_messages.add(user_row)
        conv.message_count += 1
        conv.title = conv.title or text.strip().splitlines()[0][:60]
        await self.uow.flush()

        turn = await EmployeeAgent(self.uow).run(
            AgentMessage(
                id=user_row.id,
                user_id=user.id,
                organization_id=org_id,
                conversation_id=conv.id,
                channel=CHANNEL,
                content=text,
            ),
            principal,
            conv,
            org_settings,
        )
        self.uow.employee_messages.add(
            EmployeeMessage(
                organization_id=org_id,
                conversation_id=conv.id,
                user_id=user.id,
                channel=CHANNEL,
                role="assistant",
                content=turn.text,
                delivery_status="sent",
                agent_run_id=turn.run.id,
            )
        )
        conv.message_count += 1
        await self.uow.commit()

        approval = None
        if turn.approval is not None:
            toolset = await build_employee_toolset(self.uow, org_settings)
            tool = toolset.get(turn.approval.tool_name)
            approval = {
                "id": str(turn.approval.id),
                "code": turn.approval.code,
                "tool": turn.approval.tool_name,
                "summary": turn.approval.summary,
                "expires_at": turn.approval.expires_at.isoformat(),
                "risk": str(tool.risk_level) if tool else ToolRisk.HIGH_RISK_WRITE.value,
                "kind": "send_message" if turn.approval.tool_name in SEND_TOOLS else "action",
                "details": _send_details(turn.approval.arguments) if turn.approval.tool_name in SEND_TOOLS else None,
            }
        return {
            "reply": turn.text,
            "run_id": str(turn.run.id),
            "status": str(turn.status),
            "tools_used": turn.result.tools_used,
            "approval": approval,
        }

    async def decide(self, user: User, org_id: uuid.UUID, approval_id: uuid.UUID, decision: str) -> dict:
        from app.services.agent.approvals import ApprovalService

        approval = await self.uow.agent_approvals.get_for_org(approval_id, org_id)
        # Same rule as WhatsApp: only the user who asked for the action can decide it here.
        if approval is None or approval.actor_user_id != user.id:
            raise PermissionDeniedError("You can only decide your own AI employee requests")
        service, actor = ApprovalService(self.uow), f"user:{user.id}:playground"
        result = await (
            service.approve(approval, actor=actor) if decision == "approve" else service.reject(approval, actor=actor)
        )
        await self.uow.commit()
        conv = await self._conversation(await self._principal(user, org_id, frozenset()), create=False)
        if conv is not None:
            self.uow.employee_messages.add(
                EmployeeMessage(
                    organization_id=org_id,
                    conversation_id=conv.id,
                    user_id=user.id,
                    channel=CHANNEL,
                    role="assistant",
                    content=result.message,
                    delivery_status="sent",
                )
            )
            conv.message_count += 1
            await self.uow.commit()
        return {"ok": result.ok, "message": result.message, "status": str(approval.status)}


def _send_details(arguments: dict | None) -> dict:
    """Exactly what will be sent - shown in the dashboard confirmation card."""
    args = arguments or {}
    return {
        "to": "+" + str(args.get("to", "")).lstrip("+"),
        "text": str(args.get("text", "")),
        "device": args.get("device"),
        "name": args.get("recipient_name"),
        "known": bool(args.get("known_contact")),
    }
