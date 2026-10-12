"""AI employee orchestrator: one turn of a linked user's request, executed with that user's permissions.

AgentMessage + principal -> context (system rules, org notes, summary, recent transcript) -> shared bounded
loop (AgentRuntime.execute) -> tools wrapping existing OpenMaytapi services -> reply / approval request
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.channels.base import AgentMessage
from app.core.config import settings
from app.db.uow import UnitOfWork
from app.domain.enums import AgentRunStatus, ContactRole, ToolRisk
from app.infra.llm.base import LLMMessage, ToolSpec
from app.infra.llm.factory import get_llm
from app.infra.llm.tokens import estimate_message_tokens
from app.models.agent import AgentApproval, AgentRun
from app.models.employee import EmployeeConversation, EmployeeSettings
from app.services.agent.runtime import AgentResult, AgentRuntime
from app.services.agent.security import TrustLevel, wrap_untrusted
from app.services.agent.tools.base import ToolContext
from app.services.employee.identity import EmployeePrincipal
from app.services.employee.prompts import CONTEXT_HEADER, render_employee_prompt
from app.services.employee.tools import build_employee_toolset


@dataclass
class EmployeeTurnResult:
    result: AgentResult

    @property
    def text(self) -> str:
        return self.result.text

    @property
    def approval(self) -> AgentApproval | None:
        return self.result.approval

    @property
    def run(self) -> AgentRun:
        return self.result.run

    @property
    def status(self) -> AgentRunStatus:
        return self.result.status


# Tools that put a message in front of someone else. They always stop for an explicit Send / Don't send.
SEND_TOOLS = frozenset({"send_customer_message"})


def _recipient(args: dict) -> str:
    number = "+" + str(args.get("to", "")).lstrip("+")
    if args.get("recipient_name"):
        return f"{args['recipient_name']} ({number})"
    return f"{number} ⚠️ not in your chats - check the number"


def approval_prompt(approval: AgentApproval, risk: str) -> str:
    """Deterministic (never model-written) approval request shown above the Approve/Reject buttons."""
    if approval.tool_name in SEND_TOOLS:
        args = approval.arguments or {}
        return (
            "✉️ *Send this WhatsApp message?*\n"
            f"To: {_recipient(args)}\n\n"
            f"{args.get('text', '')}\n\n"
            f"Check the recipient and text, then tap *Send* / *Don't send* "
            f"(or reply *APPROVE {approval.code}* / *REJECT {approval.code}*). Nothing is sent until you confirm. "
            f"Expires {approval.expires_at:%H:%M} UTC."
        )
    label = "CRITICAL" if risk == ToolRisk.CRITICAL else "High risk"
    return (
        f"⚠️ *Approval needed — {label}*\n{approval.summary}\n\n"
        f"Tap *Approve* / *Reject*, or reply *APPROVE {approval.code}* / *REJECT {approval.code}*. "
        f"Expires {approval.expires_at:%H:%M} UTC."
    )


class EmployeeAgent:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def run(
        self,
        message: AgentMessage,
        principal: EmployeePrincipal,
        conversation: EmployeeConversation,
        org_settings: EmployeeSettings,
    ) -> EmployeeTurnResult:
        toolset = await build_employee_toolset(self.uow, org_settings)
        llm = get_llm(org_settings.llm_provider, org_settings.model)
        run = AgentRun(
            organization_id=principal.org_id,
            actor_user_id=principal.user.id,
            employee_conversation_id=conversation.id,
            source="employee",
            provider=llm.name,
            model=llm.model,
            status=AgentRunStatus.RUNNING,
            started_at=datetime.now(UTC),
        )
        self.uow.agent_runs.add(run)
        await self.uow.flush()
        tool_ctx = ToolContext(
            uow=self.uow,
            org_id=principal.org_id,
            role=ContactRole.EMPLOYEE,
            run_id=run.id,
            permissions=principal.permissions,
            actor_user_id=principal.user.id,
            employee_conversation_id=conversation.id,
            approve_all_writes=org_settings.approval_policy == "strict",
            extras={"principal": principal},
        )

        async def build_context(specs: list[ToolSpec]) -> tuple[list[LLMMessage], str, dict[str, Any]]:
            return await self._context(message, principal, conversation, org_settings, specs)

        runtime = AgentRuntime(self.uow, llm, toolset, None, business=principal.organization.name)
        if org_settings.daily_token_limit:
            runtime.daily_token_limit = org_settings.daily_token_limit
        result = await runtime.execute(
            run,
            role=ContactRole.EMPLOYEE,
            tool_ctx=tool_ctx,
            build_context=build_context,
            approval_text=lambda approval: approval_prompt(approval, self._risk_of(toolset, approval.tool_name)),
        )
        run.reply_text = result.text
        await self.uow.flush()
        return EmployeeTurnResult(result)

    @staticmethod
    def _risk_of(toolset: Any, name: str) -> str:
        tool = toolset.get(name)
        return str(tool.risk_level) if tool else ToolRisk.HIGH_RISK_WRITE

    async def _context(
        self,
        message: AgentMessage,
        principal: EmployeePrincipal,
        conversation: EmployeeConversation,
        org_settings: EmployeeSettings,
        specs: list[ToolSpec],
    ) -> tuple[list[LLMMessage], str, dict[str, Any]]:
        system = LLMMessage(
            role="system",
            content=render_employee_prompt(
                principal=principal, tool_names=[s.name for s in specs], org_notes=org_settings.instructions
            ),
        )
        current = LLMMessage(role="user", content=message.content or "(empty message)")
        budget = (
            settings.agent_max_context_tokens
            - settings.llm_max_output_tokens
            - int(settings.agent_max_context_tokens * 0.25)
        )
        budget -= estimate_message_tokens(system) + estimate_message_tokens(current)

        blocks: list[str] = []
        if conversation.summary:
            blocks.append(
                wrap_untrusted(conversation.summary, kind=TrustLevel.RETRIEVED, source="conversation summary")
            )
        history: list[LLMMessage] = []
        recent = await self.uow.employee_messages.recent(
            conversation.id, after=conversation.summary_through, limit=settings.agent_recent_message_window
        )
        for row in reversed(recent):
            # The current message is appended separately. Match it by id, or by WhatsApp message id when there is
            # one: playground messages have none, and None == None would silently drop the whole history.
            same_external = message.external_message_id is not None and row.external_message_id == (
                message.external_message_id
            )
            if row.id == message.id or same_external or not row.content:
                continue
            item = LLMMessage(role="assistant" if row.role == "assistant" else "user", content=row.content)
            cost = estimate_message_tokens(item)
            if cost > budget:
                break
            history.append(item)
            budget -= cost
        history.reverse()
        messages = [system, *history]
        if blocks:
            messages.append(LLMMessage(role="user", content=CONTEXT_HEADER + "\n\n" + "\n\n".join(blocks)))
        messages.append(current)
        summary = f"Built context: {len(history)} recent message(s)" + (", conversation summary" if blocks else "")
        return messages, summary, {"history": len(history), "acting_as": str(principal.user.id)}
