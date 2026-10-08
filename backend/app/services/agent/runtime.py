"""Agent runtime: a bounded reason -> act -> observe loop.

    context -> LLM -> (tool calls? -> executor -> observations -> LLM)* -> final answer

Guards: max steps, max tool calls, per-tool cap, duplicate-call suppression, wall-clock deadline, per-run cost
ceiling and a per-org daily token budget. Only safe execution metadata is persisted as AgentSteps.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import AgentRunStatus, ContactRole
from app.infra.llm.base import LLMMessage, LLMProvider, LLMResponse, ToolCallRequest, ToolSpec
from app.infra.llm.errors import LLMError
from app.infra.llm.pricing import estimate_cost
from app.infra.redis import get_redis
from app.models.agent import AgentApproval, AgentConfig, AgentRun, AgentStep
from app.services.agent.context import AgentTurn, ContextBuilder
from app.services.agent.security import TrustLevel, wrap_untrusted
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.executor import ToolExecutor
from app.services.agent.tools.registry import Toolset
from app.services.agent.util import stable_hash

logger = get_logger("agent.runtime")

FALLBACK_ERROR = "Sorry, I'm having trouble right now. Please try again in a moment."
FALLBACK_BUDGET = "Sorry, I can't reply right now. A team member will get back to you."
_MAX_OBSERVATION_CHARS = 6000


@dataclass
class AgentResult:
    text: str
    run: AgentRun
    status: AgentRunStatus
    approval: AgentApproval | None = None
    tools_used: list[str] = field(default_factory=list)
    handoff: bool = False


def _day_key(org_id: object) -> str:
    return f"agent:tokens:{org_id}:{datetime.now(UTC):%Y%m%d}"


async def org_tokens_today(org_id: object) -> int:
    try:
        return int(await get_redis().get(_day_key(org_id)) or 0)
    except Exception:
        return 0


class AgentRuntime:
    def __init__(
        self, uow: UnitOfWork, llm: LLMProvider, toolset: Toolset, config: AgentConfig | None, *, business: str
    ) -> None:
        self.uow = uow
        self.llm = llm
        self.toolset = toolset
        self.config = config
        self.business = business
        self.executor = ToolExecutor(toolset)
        self.daily_token_limit: int | None = None  # per-org override (AI employee settings)

    async def run(self, turn: AgentTurn) -> AgentResult:
        run = AgentRun(
            organization_id=turn.org_id,
            device_id=turn.device_id,
            conversation_id=turn.conversation.id if turn.conversation else None,
            contact_id=turn.contact.id if turn.contact else None,
            trigger_message_id=turn.trigger_message_id,
            source=turn.source,
            provider=self.llm.name,
            model=self.llm.model,
            status=AgentRunStatus.RUNNING,
            started_at=datetime.now(UTC),
        )
        self.uow.agent_runs.add(run)
        await self.uow.flush()
        tool_ctx = ToolContext(
            uow=self.uow,
            org_id=turn.org_id,
            role=turn.role,
            config=self.config,
            device_id=turn.device_id,
            contact=turn.contact,
            conversation_id=turn.conversation.id if turn.conversation else None,
            run_id=run.id,
        )

        async def build_context(specs: list[ToolSpec]) -> tuple[list[LLMMessage], str, dict[str, Any]]:
            built = await ContextBuilder(self.uow).build(turn, self.config, specs, self.business)
            meta = {
                "estimated_tokens": built.estimated_tokens,
                "memories": built.memories,
                "documents": built.documents,
                "history": built.history_messages,
            }
            return list(built.messages), built.describe(), meta

        return await self.execute(
            run,
            role=turn.role,
            tool_ctx=tool_ctx,
            build_context=build_context,
            approval_text=lambda approval: approval_message(approval, turn.role),
        )

    async def execute(
        self,
        run: AgentRun,
        *,
        role: ContactRole,
        tool_ctx: ToolContext,
        build_context: Callable[[list[ToolSpec]], Awaitable[tuple[list[LLMMessage], str, dict[str, Any]]]],
        approval_text: Callable[[AgentApproval], str],
    ) -> AgentResult:
        """The bounded reason -> act -> observe loop, shared by every agent built on this runtime.

        ``run`` must already be added to the unit of work. ``build_context`` receives the tool specs available
        to ``role`` and returns ``(messages, safe summary, step metadata)``.
        """
        org_id = run.organization_id
        started = time.perf_counter()
        step_index = 0

        async def step(step_type: str, summary: str, **meta: Any) -> None:
            nonlocal step_index
            self.uow.agent_steps.add(
                AgentStep(
                    organization_id=org_id,
                    run_id=run.id,
                    step_index=step_index,
                    step_type=step_type,
                    summary=summary[:500],
                    input_tokens=int(meta.pop("input_tokens", 0) or 0),
                    output_tokens=int(meta.pop("output_tokens", 0) or 0),
                    latency_ms=meta.pop("latency_ms", None),
                    meta=meta,
                )
            )
            step_index += 1
            await self.uow.flush()

        def finish(
            status: AgentRunStatus,
            text: str,
            *,
            error: str | None = None,
            approval: AgentApproval | None = None,
            tools: list[str] | None = None,
            handoff: bool = False,
        ) -> AgentResult:
            run.status = status
            run.error = error
            run.finished_at = datetime.now(UTC)
            run.latency_ms = int((time.perf_counter() - started) * 1000)
            run.steps_count = step_index
            logger.info(
                "agent_run_finished",
                run_id=str(run.id),
                org_id=str(org_id),
                status=status.value,
                steps=step_index,
                tool_calls=run.tool_calls_count,
                total_tokens=run.total_tokens,
                cost=float(run.estimated_cost or 0),
                latency_ms=run.latency_ms,
                model=run.model,
            )
            return AgentResult(
                text=text, run=run, status=status, approval=approval, tools_used=tools or [], handoff=handoff
            )

        limit = (
            self.daily_token_limit
            or (self.config.daily_token_limit if self.config and self.config.daily_token_limit else None)
            or settings.agent_org_daily_token_limit
        )
        if await org_tokens_today(org_id) >= limit:
            await step("guard", "Daily token budget exhausted")
            return finish(AgentRunStatus.LIMIT_REACHED, FALLBACK_BUDGET, error="daily_token_limit")

        specs = self.toolset.specs_for(role)
        messages, context_summary, context_meta = await build_context(specs)
        await step("context", context_summary, **context_meta)
        deadline = time.monotonic() + settings.agent_max_execution_seconds
        seen: dict[str, str] = {}
        per_tool: dict[str, int] = {}
        tools_used: list[str] = []

        def remaining() -> float:
            return max(deadline - time.monotonic(), 0.0)

        for _ in range(settings.agent_max_steps):
            if remaining() <= 1:
                await step("guard", "Execution time limit reached")
                break
            if float(run.estimated_cost or 0) >= settings.agent_max_run_cost_usd:
                await step("guard", "Run cost limit reached")
                break
            try:
                resp = await asyncio.wait_for(self.llm.generate_with_tools(messages, specs), timeout=remaining())
            except (TimeoutError, LLMError) as exc:
                await step("guard", f"Model call failed: {type(exc).__name__}")
                logger.warning("agent_llm_failed", run_id=str(run.id), error=str(exc)[:300])
                return finish(AgentRunStatus.FAILED, FALLBACK_ERROR, error=str(exc)[:500], tools=tools_used)
            await self._account(run, resp)
            await step(
                "llm_call",
                f"Model requested {len(resp.tool_calls)} tool call(s)" if resp.tool_calls else "Generated response",
                input_tokens=resp.usage.input_tokens,
                output_tokens=resp.usage.output_tokens,
                latency_ms=resp.latency_ms,
                model=resp.model,
                provider=resp.provider,
                tools=[c.name for c in resp.tool_calls],
            )
            if not resp.tool_calls and not resp.text.strip() and remaining() > 1:
                # Empty answer (typically a reasoning model that used its whole output budget): retry once with
                # a bigger budget rather than replying with a canned non-answer.
                await step("guard", f"Empty model answer (stop: {resp.stop_reason}); retrying once")
                try:
                    resp = await asyncio.wait_for(
                        self.llm.generate_with_tools(messages, specs, max_tokens=settings.llm_max_output_tokens * 4),
                        timeout=remaining(),
                    )
                    await self._account(run, resp)
                except (TimeoutError, LLMError) as exc:
                    logger.warning("agent_llm_retry_failed", run_id=str(run.id), error=str(exc)[:300])
            if not resp.tool_calls:
                text = resp.text.strip() or "Sorry - I couldn't finish that answer. Please send it again."
                return finish(
                    AgentRunStatus.COMPLETED, text, tools=tools_used, handoff=bool(tool_ctx.extras.get("handoff"))
                )

            messages.append(LLMMessage(role="assistant", content=resp.text, tool_calls=resp.tool_calls))
            for call in resp.tool_calls:
                observation, is_error, approval = await self._handle_call(
                    call, tool_ctx, run, seen, per_tool, tools_used, step
                )
                if approval is not None:
                    return finish(
                        AgentRunStatus.AWAITING_APPROVAL,
                        approval_text(approval),
                        approval=approval,
                        tools=tools_used,
                    )
                messages.append(
                    LLMMessage(
                        role="tool", tool_call_id=call.id, name=call.name, content=observation, is_error=is_error
                    )
                )
        else:
            await step("guard", "Step limit reached")

        # Limits hit: one final tool-free call so the contact still gets a useful answer.
        try:
            messages.append(
                LLMMessage(
                    role="user",
                    content=(
                        "[Platform notice] The step/time budget for this request is exhausted. Using only what "
                        "you have gathered, give the contact your best final answer now and mention anything you "
                        "could not do."
                    ),
                )
            )
            resp = await asyncio.wait_for(self.llm.generate(messages), timeout=max(remaining(), 15))
            await self._account(run, resp)
            await step(
                "llm_call",
                "Generated final response after limit",
                input_tokens=resp.usage.input_tokens,
                output_tokens=resp.usage.output_tokens,
                latency_ms=resp.latency_ms,
            )
            return finish(AgentRunStatus.LIMIT_REACHED, resp.text.strip() or FALLBACK_ERROR, tools=tools_used)
        except (TimeoutError, LLMError) as exc:
            return finish(AgentRunStatus.FAILED, FALLBACK_ERROR, error=str(exc)[:500], tools=tools_used)

    async def _handle_call(
        self,
        call: ToolCallRequest,
        ctx: ToolContext,
        run: AgentRun,
        seen: dict[str, str],
        per_tool: dict[str, int],
        tools_used: list[str],
        step: Any,
    ) -> tuple[str, bool, AgentApproval | None]:
        key = stable_hash({"tool": call.name, "args": call.arguments, "raw": call.raw_arguments})
        if key in seen:
            await step("guard", f"Skipped duplicate call to {call.name}", tool=call.name)
            return "You already called this tool with identical arguments. Previous result:\n" + seen[key], False, None
        if run.tool_calls_count >= settings.agent_max_tool_calls:
            await step("guard", "Tool call limit reached", tool=call.name)
            return "Tool call limit reached for this request. Answer with the information you have.", True, None
        if per_tool.get(call.name, 0) >= settings.agent_max_calls_per_tool:
            await step("guard", f"Per-tool limit reached for {call.name}", tool=call.name)
            return f"{call.name} has been called too many times in this request.", True, None

        run.tool_calls_count += 1
        per_tool[call.name] = per_tool.get(call.name, 0) + 1
        outcome = await self.executor.execute(call, ctx)
        tools_used.append(call.name)
        summary = outcome.result.summary or outcome.result.error or outcome.status.value
        await step(
            "tool_call",
            f"Used {call.name} - {summary}",
            tool=call.name,
            status=outcome.status.value,
            tool_call_id=str(outcome.tool_call.id) if outcome.tool_call else None,
            latency_ms=outcome.tool_call.latency_ms if outcome.tool_call else None,
        )
        if outcome.approval is not None:
            return "", False, outcome.approval
        if outcome.result.ok:
            payload = json.dumps(outcome.result.data, default=str, ensure_ascii=False)[:_MAX_OBSERVATION_CHARS]
            content = (
                wrap_untrusted(payload, kind=TrustLevel.TOOL_OUTPUT, source=call.name, max_chars=_MAX_OBSERVATION_CHARS)
                if outcome.result.untrusted
                else payload
            )
            seen[key] = content
            return content, False, None
        error = f"Tool error: {outcome.result.error or 'unknown error'}"
        seen[key] = error
        return error, True, None

    async def _account(self, run: AgentRun, resp: LLMResponse) -> None:
        run.input_tokens += resp.usage.input_tokens
        run.output_tokens += resp.usage.output_tokens
        run.total_tokens = run.input_tokens + run.output_tokens
        cost = estimate_cost(resp.model or run.model, resp.usage.input_tokens, resp.usage.output_tokens)
        run.estimated_cost = Decimal(str(float(run.estimated_cost or 0) + cost))  # type: ignore[assignment]
        try:
            redis = get_redis()
            key = _day_key(run.organization_id)
            await redis.incrby(key, resp.usage.total_tokens)
            await redis.expire(key, 2 * 86_400)
        except Exception:  # accounting must never break a run
            logger.warning("agent_usage_counter_failed", exc_info=True)


def approval_message(approval: AgentApproval, role: object) -> str:
    """Deterministic text (not model-written) so the approval code is always exactly right."""
    from app.domain.enums import ContactRole

    if role == ContactRole.OPERATOR:
        return (
            "⚠️ *Approval required*\n"
            f"{approval.summary}\n\n"
            f"Reply *APPROVE {approval.code}* to run it, or */cancel {approval.code}*.\n"
            f"Expires {approval.expires_at:%H:%M} UTC."
        )
    return "I've passed your request to our team for approval. I'll message you here as soon as it's been reviewed."
