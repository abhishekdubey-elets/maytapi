"""Human-in-the-loop approvals.

A decision is made by deterministic code, triggered either by an org member in the dashboard
(``agent:approve`` permission) or by a designated *operator* number replying ``APPROVE <code>`` on WhatsApp.
The model has no path to approve anything. Before executing we re-check: still pending (atomic
compare-and-set), not expired, argument integrity (hash), tool still enabled, and that the requester's role is
still allowed to use the tool.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import ApprovalStatus, ContactRole
from app.models.agent import AgentApproval
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.executor import ToolExecutor
from app.services.agent.tools.registry import build_toolset
from app.services.agent.util import stable_hash

logger = get_logger("agent.approvals")


@dataclass
class ApprovalDecision:
    ok: bool
    message: str
    approval: AgentApproval
    executed: bool = False


class ApprovalService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def expire_stale(self, org_id: uuid.UUID | None = None) -> int:
        return await self.uow.agent_approvals.expire_stale(datetime.now(UTC), org_id)

    async def approve(self, approval: AgentApproval, *, actor: str) -> ApprovalDecision:
        now = datetime.now(UTC)
        if approval.status != ApprovalStatus.PENDING:
            return ApprovalDecision(False, f"This request is already {approval.status}.", approval)
        if approval.expires_at < now:
            await self._set(approval, ApprovalStatus.EXPIRED, "system")
            return ApprovalDecision(False, "This approval request has expired.", approval)

        if approval.actor_user_id is not None:
            return await self._approve_employee(approval, actor=actor)

        config = await self.uow.agent_configs.resolve(approval.organization_id, approval.device_id)
        toolset = await build_toolset(self.uow, approval.organization_id, config)
        tool = toolset.get(approval.tool_name)
        contact = await self.uow.agent_contacts.get(approval.contact_id) if approval.contact_id else None
        role = ContactRole(approval.requester_role)
        if tool is None:
            await self._set(approval, ApprovalStatus.FAILED, actor)
            return ApprovalDecision(False, "That action is no longer available.", approval)
        if role not in tool.allowed_roles or (contact is not None and contact.is_blocked):
            await self._set(approval, ApprovalStatus.REJECTED, "system")
            return ApprovalDecision(False, "The requester is no longer allowed to run this action.", approval)
        if stable_hash({"tool": approval.tool_name, "args": approval.arguments}) != approval.args_hash:
            await self._set(approval, ApprovalStatus.FAILED, "system")
            logger.error("agent_approval_integrity_failed", approval_id=str(approval.id))
            return ApprovalDecision(False, "The request failed an integrity check and was not run.", approval)

        if not await self._set(approval, ApprovalStatus.APPROVED, actor):
            return ApprovalDecision(False, "This request was already handled.", approval)
        self.uow.audit.record(
            action="agent.approval.approved",
            organization_id=approval.organization_id,
            target_type="agent_approval",
            target_id=str(approval.id),
            metadata={"tool": approval.tool_name, "actor": actor},
        )

        ctx = ToolContext(
            uow=self.uow,
            org_id=approval.organization_id,
            role=role,
            config=config,
            device_id=approval.device_id,
            contact=contact,
            conversation_id=approval.conversation_id,
            run_id=approval.run_id,
            extras={"approval_id": str(approval.id)},
        )
        outcome = await ToolExecutor(toolset).run_validated(tool, tool.validate(approval.arguments), ctx)
        approval.status = ApprovalStatus.EXECUTED if outcome.result.ok else ApprovalStatus.FAILED
        approval.result = {"summary": outcome.result.summary, "error": outcome.result.error}
        await self.uow.flush()
        if outcome.result.ok:
            return ApprovalDecision(True, f"✅ Approved and done: {outcome.result.summary}.", approval, executed=True)
        return ApprovalDecision(
            False, f"Approved, but the action failed: {outcome.result.error}", approval, executed=True
        )

    async def _approve_employee(self, approval: AgentApproval, *, actor: str) -> ApprovalDecision:
        """AI-employee approval: runs as the requesting user, re-checking their *current* access and permissions."""
        from app.domain.enums import MembershipStatus, UserStatus
        from app.domain.permissions import ALL_PERMISSIONS
        from app.services.employee.tools import build_employee_toolset

        user = await self.uow.users.get(approval.actor_user_id)  # type: ignore[arg-type]
        membership = await self.uow.memberships.get_for_user_org(user.id, approval.organization_id) if user else None
        if (
            user is None
            or user.status != UserStatus.ACTIVE
            or membership is None
            or (membership.status != MembershipStatus.ACTIVE)
        ):
            await self._set(approval, ApprovalStatus.REJECTED, "system")
            return ApprovalDecision(False, "The requester no longer has access to this organization.", approval)
        permissions = frozenset(ALL_PERMISSIONS) if user.is_superadmin else frozenset(membership.role.permission_codes)
        org_settings = await self.uow.employee_settings.get_by_org(approval.organization_id)
        toolset = await build_employee_toolset(self.uow, org_settings)
        tool = toolset.get(approval.tool_name)
        if tool is None:
            await self._set(approval, ApprovalStatus.FAILED, actor)
            return ApprovalDecision(False, "That action is no longer available.", approval)
        missing = sorted(tool.required_permissions - permissions)
        if missing:
            await self._set(approval, ApprovalStatus.REJECTED, "system")
            return ApprovalDecision(False, f"The requester no longer has permission ({', '.join(missing)}).", approval)
        if stable_hash({"tool": approval.tool_name, "args": approval.arguments}) != approval.args_hash:
            await self._set(approval, ApprovalStatus.FAILED, "system")
            logger.error("agent_approval_integrity_failed", approval_id=str(approval.id))
            return ApprovalDecision(False, "The request failed an integrity check and was not run.", approval)
        if not await self._set(approval, ApprovalStatus.APPROVED, actor):
            return ApprovalDecision(False, "This request was already handled.", approval)
        self.uow.audit.record(
            action="agent.approval.approved",
            organization_id=approval.organization_id,
            actor_user_id=user.id,
            target_type="agent_approval",
            target_id=str(approval.id),
            metadata={"tool": approval.tool_name, "actor": actor, "channel": "employee"},
        )
        ctx = ToolContext(
            uow=self.uow,
            org_id=approval.organization_id,
            role=ContactRole.EMPLOYEE,
            run_id=approval.run_id,
            permissions=permissions,
            actor_user_id=user.id,
            employee_conversation_id=approval.employee_conversation_id,
            extras={"approval_id": str(approval.id)},
        )
        outcome = await ToolExecutor(toolset).run_validated(tool, tool.validate(approval.arguments), ctx)
        approval.status = ApprovalStatus.EXECUTED if outcome.result.ok else ApprovalStatus.FAILED
        approval.result = {"summary": outcome.result.summary, "error": outcome.result.error}
        await self.uow.flush()
        if outcome.result.ok:
            return ApprovalDecision(True, f"✅ Done: {outcome.result.summary}.", approval, executed=True)
        return ApprovalDecision(False, f"Approved, but it failed: {outcome.result.error}", approval, executed=True)

    async def reject(
        self, approval: AgentApproval, *, actor: str, status: ApprovalStatus = ApprovalStatus.REJECTED
    ) -> ApprovalDecision:
        if not await self._set(approval, status, actor):
            return ApprovalDecision(False, f"This request is already {approval.status}.", approval)
        self.uow.audit.record(
            action=f"agent.approval.{status.value}",
            organization_id=approval.organization_id,
            target_type="agent_approval",
            target_id=str(approval.id),
            metadata={"tool": approval.tool_name, "actor": actor},
        )
        return ApprovalDecision(True, "The request was declined. Nothing was changed.", approval)

    async def _set(self, approval: AgentApproval, status: ApprovalStatus, actor: str) -> bool:
        changed = await self.uow.agent_approvals.transition(approval.id, to=status, actor=actor, now=datetime.now(UTC))
        await self.uow.session.refresh(approval)
        return changed


def requester_notice(decision: ApprovalDecision) -> str | None:
    """Message for a *customer* whose request was decided (operators see the decision text directly)."""
    approval = decision.approval
    if approval.requester_role == ContactRole.OPERATOR:
        return None
    if approval.status == ApprovalStatus.EXECUTED:
        return "Good news - our team approved your request and it's done. ✅"
    if approval.status in (ApprovalStatus.REJECTED, ApprovalStatus.CANCELLED):
        return "Our team reviewed your request and couldn't approve it this time. Reply here if you need anything else."
    if approval.status == ApprovalStatus.FAILED:
        return "Your request was approved, but something went wrong while completing it. Our team will follow up."
    return None
