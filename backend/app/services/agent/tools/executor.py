"""Tool execution boundary: role check, argument validation, approval gating, timeout, audit.

The model only *proposes* tool calls. Whether a call runs is decided here, by deterministic code.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.domain.enums import EventType, ToolCallStatus, ToolRisk
from app.infra.llm.base import ToolCallRequest
from app.models.agent import AgentApproval, AgentToolCall
from app.services.agent.tools.base import Tool, ToolContext, ToolResult
from app.services.agent.tools.registry import Toolset
from app.services.agent.util import approval_code, stable_hash, truncate_json

logger = get_logger("agent.tools")

_APPROVAL_ALWAYS = {ToolRisk.HIGH_RISK_WRITE, ToolRisk.CRITICAL}


def needs_approval(risk: ToolRisk, *, strict: bool = False) -> bool:
    """High-risk and critical actions always stop for a human; under a strict policy every write does."""
    return risk in _APPROVAL_ALWAYS or (strict and risk is ToolRisk.LOW_RISK_WRITE)


@dataclass
class ToolOutcome:
    status: ToolCallStatus
    result: ToolResult
    tool_call: AgentToolCall | None = None
    approval: AgentApproval | None = None


class ToolExecutor:
    def __init__(self, toolset: Toolset) -> None:
        self.toolset = toolset

    async def execute(self, call: ToolCallRequest, ctx: ToolContext) -> ToolOutcome:
        tool = self.toolset.get(call.name)
        if tool is None:
            return await self._record(
                ctx,
                call.name,
                "unknown",
                call.arguments,
                ToolCallStatus.INVALID,
                ToolResult(ok=False, error=f"Unknown tool '{call.name}'."),
            )
        if ctx.role not in tool.allowed_roles:
            outcome = await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                call.arguments,
                ToolCallStatus.DENIED,
                ToolResult(ok=False, error="This action isn't available in this chat."),
            )
            ctx.uow.audit.record(
                action="agent.tool.denied",
                organization_id=ctx.org_id,
                target_type="agent_tool",
                target_id=tool.name,
                metadata={"role": str(ctx.role)},
            )
            return outcome
        if ctx.permissions is not None:
            missing = sorted(tool.required_permissions - ctx.permissions)
            if missing:
                outcome = await self._record(
                    ctx,
                    tool.name,
                    tool.risk_level,
                    call.arguments,
                    ToolCallStatus.DENIED,
                    ToolResult(ok=False, error=f"You don't have permission for this ({', '.join(missing)})."),
                )
                ctx.uow.audit.record(
                    action="agent.tool.denied",
                    organization_id=ctx.org_id,
                    actor_user_id=ctx.actor_user_id,
                    target_type="agent_tool",
                    target_id=tool.name,
                    metadata={"missing_permissions": missing},
                )
                return outcome
        if call.raw_arguments is not None:
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                {"raw": call.raw_arguments[:500]},
                ToolCallStatus.INVALID,
                ToolResult(ok=False, error="Arguments were not valid JSON."),
            )
        try:
            args = tool.validate(call.arguments)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()[:5])
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                call.arguments,
                ToolCallStatus.INVALID,
                ToolResult(ok=False, error=f"Invalid arguments - {problems}"),
            )
        except ValueError as exc:
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                call.arguments,
                ToolCallStatus.INVALID,
                ToolResult(ok=False, error=f"Invalid arguments - {exc}"),
            )

        try:
            args = await tool.resolve(args, ctx)
        except AppError as exc:
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                call.arguments,
                ToolCallStatus.INVALID,
                ToolResult(ok=False, error=exc.message),
            )

        if needs_approval(tool.risk_level, strict=ctx.approve_all_writes):
            return await self._request_approval(tool, args, ctx)
        return await self.run_validated(tool, args, ctx)

    async def run_validated(self, tool: Tool, args: BaseModel, ctx: ToolContext) -> ToolOutcome:
        """Execute an already-validated (and, when required, human-approved) call."""
        timeout = tool.timeout_seconds or settings.agent_tool_timeout_seconds
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(tool.execute(args, ctx), timeout=timeout)
            status = ToolCallStatus.SUCCEEDED if result.ok else ToolCallStatus.FAILED
        except TimeoutError:
            result = ToolResult(ok=False, error=f"The {tool.name} action timed out.")
            status = ToolCallStatus.TIMEOUT
        except AppError as exc:  # domain rule from an existing service (e.g. "Cannot pause a completed job")
            result = ToolResult(ok=False, error=exc.message)
            status = ToolCallStatus.FAILED
        except Exception as exc:  # one tool failing must never crash the agent
            logger.exception("agent_tool_failed", tool=tool.name, error_type=type(exc).__name__)
            result = ToolResult(ok=False, error=f"The {tool.name} action is unavailable right now.")
            status = ToolCallStatus.FAILED
        latency = int((time.perf_counter() - started) * 1000)
        outcome = await self._record(
            ctx, tool.name, tool.risk_level, args.model_dump(mode="json"), status, result, latency_ms=latency
        )
        if tool.risk_level is not ToolRisk.READ_ONLY:
            ctx.uow.audit.record(
                action=f"agent.tool.{status}",
                organization_id=ctx.org_id,
                target_type="agent_tool",
                target_id=tool.name,
                metadata={"tool_call_id": str(outcome.tool_call.id) if outcome.tool_call else None},
            )
        return outcome

    async def _request_approval(self, tool: Tool, args: BaseModel, ctx: ToolContext) -> ToolOutcome:
        from app.services.webhook_service import WebhookService

        args_json = args.model_dump(mode="json")
        try:
            preview = await asyncio.wait_for(
                tool.preview(args, ctx), timeout=tool.timeout_seconds or settings.agent_tool_timeout_seconds
            )
        except AppError as exc:
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                args_json,
                ToolCallStatus.FAILED,
                ToolResult(ok=False, error=exc.message),
            )
        except Exception:
            logger.exception("agent_tool_preview_failed", tool=tool.name)
            return await self._record(
                ctx,
                tool.name,
                tool.risk_level,
                args_json,
                ToolCallStatus.FAILED,
                ToolResult(ok=False, error=f"I couldn't prepare the {tool.name} action."),
            )
        outcome = await self._record(
            ctx,
            tool.name,
            tool.risk_level,
            args_json,
            ToolCallStatus.APPROVAL_REQUIRED,
            ToolResult(ok=True, untrusted=False, summary=f"Approval requested for {tool.name}", data=preview.impact),
        )
        approval = AgentApproval(
            organization_id=ctx.org_id,
            device_id=ctx.device_id,
            conversation_id=ctx.conversation_id,
            contact_id=ctx.contact.id if ctx.contact else None,
            run_id=ctx.run_id,
            tool_call_id=outcome.tool_call.id if outcome.tool_call else None,
            actor_user_id=ctx.actor_user_id,
            employee_conversation_id=ctx.employee_conversation_id,
            requester_role=ctx.role,
            tool_name=tool.name,
            arguments=args_json,
            args_hash=stable_hash({"tool": tool.name, "args": args_json}),
            summary=preview.summary,
            code=approval_code(),
            # Critical actions get a short decision window.
            expires_at=datetime.now(UTC)
            + timedelta(minutes=10 if tool.risk_level is ToolRisk.CRITICAL else settings.agent_approval_ttl_minutes),
        )
        ctx.uow.agent_approvals.add(approval)
        await ctx.uow.flush()
        ctx.uow.audit.record(
            action="agent.approval.requested",
            organization_id=ctx.org_id,
            target_type="agent_approval",
            target_id=str(approval.id),
            metadata={"tool": tool.name},
        )
        await WebhookService(ctx.uow).record_event(
            organization_id=ctx.org_id,
            event_type=EventType.AGENT_APPROVAL_REQUESTED,
            device_id=ctx.device_id,
            data={
                "approval_id": str(approval.id),
                "tool": tool.name,
                "summary": approval.summary,
                "expires_at": approval.expires_at.isoformat(),
            },
        )
        outcome.approval = approval
        return outcome

    async def _record(
        self,
        ctx: ToolContext,
        name: str,
        risk: str,
        arguments: dict[str, Any],
        status: ToolCallStatus,
        result: ToolResult,
        latency_ms: int | None = None,
    ) -> ToolOutcome:
        row = AgentToolCall(
            organization_id=ctx.org_id,
            run_id=ctx.run_id,
            conversation_id=ctx.conversation_id,
            contact_id=ctx.contact.id if ctx.contact else None,
            actor_user_id=ctx.actor_user_id,
            tool_name=name[:80],
            risk_level=str(risk),
            arguments=truncate_json(arguments),
            args_hash=stable_hash({"tool": name, "args": arguments}),
            status=status.value,
            result=truncate_json({"summary": result.summary, "data": result.data}) if result.ok else None,
            error=result.error,
            latency_ms=latency_ms,
        )
        ctx.uow.agent_tool_calls.add(row)
        await ctx.uow.flush()
        logger.info("agent_tool_call", tool=name, status=status.value, latency_ms=latency_ms)
        return ToolOutcome(status=status, result=result, tool_call=row)
