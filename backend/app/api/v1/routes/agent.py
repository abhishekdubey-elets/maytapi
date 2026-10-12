"""AI agent API: configuration, playground, contacts, conversations, runs, tools, approvals, knowledge, stats.

Auth: dashboard JWT or API key (``get_org_context``); permissions ``agent:read`` / ``agent:write`` /
``agent:approve``. Everything is tenant-scoped through org-scoped repositories.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy import case, func, select

from app.api.deps import OrgContext, get_uow, require_any
from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.db.uow import UnitOfWork
from app.domain.enums import ApprovalStatus, ContactRole
from app.domain.permissions import Permission
from app.infra.llm.factory import default_model
from app.models.agent import AgentApproval, AgentConfig, AgentHttpTool, AgentRun, AgentToolCall
from app.schemas.agent import (
    AgentConfigBundle,
    AgentConfigIn,
    AgentConfigOut,
    ApprovalDecisionOut,
    ApprovalOut,
    ContactOut,
    ContactUpdate,
    ConversationOut,
    HttpToolCreated,
    HttpToolIn,
    HttpToolOut,
    HttpToolUpdate,
    KnowledgeDocumentOut,
    KnowledgeSearchIn,
    PlaygroundIn,
    PlaygroundOut,
    RunDetail,
    RunOut,
    StepOut,
    ToolCallOut,
    ToolInfo,
)
from app.schemas.common import Message as Ack
from app.schemas.common import Page
from app.services.agent import jobs
from app.services.agent.approvals import ApprovalService, requester_notice
from app.services.agent.context import AgentTurn
from app.services.agent.documents import detect_type
from app.services.agent.inbound import AgentInboundService
from app.services.agent.knowledge import KnowledgeService
from app.services.agent.memory import message_text
from app.services.agent.tools.http_tool import UnsafeUrlError, check_url_shape
from app.services.agent.tools.registry import BUILTIN_BY_NAME, build_toolset

router = APIRouter(prefix="/agent", tags=["ai-agent"])

_READ = require_any(Permission.AGENT_READ)
_WRITE = require_any(Permission.AGENT_WRITE)
_APPROVE = require_any(Permission.AGENT_APPROVE)


def _actor(ctx: OrgContext) -> str:
    return f"user:{ctx.actor_user_id}" if ctx.actor_user_id else f"api_key:{ctx.api_key_id}"


# =============================================================================== configuration
@router.get("/config", response_model=AgentConfigBundle)
async def get_config(ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> AgentConfigBundle:
    configs = await uow.agent_configs.list_for_org(ctx.org_id)
    default = next((c for c in configs if c.device_id is None), None)
    return AgentConfigBundle(
        default=AgentConfigOut.model_validate(default) if default else None,
        overrides=[AgentConfigOut.model_validate(c) for c in configs if c.device_id is not None],
        platform={
            "llm_provider": settings.llm_provider,
            "model": default_model(settings.llm_provider),
            "embedding_model": settings.embedding_model,
            "limits": {
                "max_steps": settings.agent_max_steps,
                "max_tool_calls": settings.agent_max_tool_calls,
                "max_context_tokens": settings.agent_max_context_tokens,
                "max_execution_seconds": settings.agent_max_execution_seconds,
                "max_run_cost_usd": settings.agent_max_run_cost_usd,
                "org_daily_token_limit": settings.agent_org_daily_token_limit,
                "contact_rate_limit_per_min": settings.agent_contact_rate_limit_per_min,
                "human_takeover_minutes": settings.agent_human_takeover_minutes,
            },
        },
    )


@router.put("/config", response_model=AgentConfigOut)
async def put_config(
    body: AgentConfigIn,
    device_id: uuid.UUID | None = Query(
        default=None, description="Omit for the org default; set for a device override"
    ),
    ctx: OrgContext = Depends(_WRITE),
    uow: UnitOfWork = Depends(get_uow),
) -> AgentConfigOut:
    if device_id is not None and await uow.devices.get_for_org(device_id, ctx.org_id) is None:
        raise NotFoundError("Device not found")
    if body.enabled_tools is not None:
        known = set(BUILTIN_BY_NAME) | {t.name for t in await uow.agent_http_tools.list_for_org(ctx.org_id)}
        unknown = sorted(set(body.enabled_tools) - known)
        if unknown:
            raise ValidationAppError(f"Unknown tools: {', '.join(unknown)}", code="unknown_tools")
    config = (
        await uow.agent_configs.get_for_device(ctx.org_id, device_id)
        if device_id
        else await uow.agent_configs.get_default(ctx.org_id)
    )
    if config is None:
        config = AgentConfig(organization_id=ctx.org_id, device_id=device_id)
        uow.agent_configs.add(config)
    for key, value in body.model_dump().items():
        setattr(config, key, value)
    uow.audit.record(
        action="agent.config.updated",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="agent_config",
        target_id=str(device_id or "default"),
        metadata={"enabled": body.enabled, "provider": body.llm_provider, "model": body.model},
    )
    await uow.commit()
    await uow.session.refresh(config)
    return AgentConfigOut.model_validate(config)


@router.delete("/config/devices/{device_id}", response_model=Ack)
async def delete_device_override(
    device_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    config = await uow.agent_configs.get_for_device(ctx.org_id, device_id)
    if config is None:
        raise NotFoundError("No override for this device")
    await uow.agent_configs.delete(config)
    await uow.commit()
    return Ack(message="Device override removed; the org default applies")


# =============================================================================== playground
@router.post("/playground", response_model=PlaygroundOut)
async def playground(
    body: PlaygroundIn, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> PlaygroundOut:
    """Talk to the agent from the dashboard - same runtime, tools and knowledge, no WhatsApp message sent."""
    if body.device_id is not None and await uow.devices.get_for_org(body.device_id, ctx.org_id) is None:
        raise NotFoundError("Device not found")
    config = await uow.agent_configs.resolve(ctx.org_id, body.device_id)
    turn = AgentTurn(
        org_id=ctx.org_id,
        text=body.message,
        role=body.role,
        device_id=body.device_id,
        history=[(t.role, t.content) for t in body.history],
        source="playground",
    )
    result = await AgentInboundService(uow).run_turn(turn, config)
    return PlaygroundOut(
        reply=result.text,
        run_id=result.run.id,
        status=str(result.status),
        tools_used=result.tools_used,
        approval_id=result.approval.id if result.approval else None,
    )


# =============================================================================== contacts
@router.get("/contacts", response_model=Page[ContactOut])
async def list_contacts(
    device_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[ContactOut]:
    page = await uow.agent_contacts.paginate(ctx.org_id, device_id=device_id, limit=limit, cursor=cursor)
    return Page(
        data=[ContactOut.model_validate(c) for c in page.items], next_cursor=page.next_cursor, has_more=page.has_more
    )


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: uuid.UUID, body: ContactUpdate, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> ContactOut:
    contact = await uow.agent_contacts.get_for_org_or_404(contact_id, ctx.org_id)
    if body.is_blocked is not None:
        contact.is_blocked = body.is_blocked
    if body.display_name is not None:
        contact.display_name = body.display_name
    if body.pause_minutes is not None:
        if body.pause_minutes == 0:
            contact.paused_until, contact.pause_reason = None, None
        else:
            contact.paused_until = datetime.now(UTC) + timedelta(minutes=body.pause_minutes)
            contact.pause_reason = "paused by team"
    uow.audit.record(
        action="agent.contact.updated",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="agent_contact",
        target_id=str(contact.id),
        metadata=body.model_dump(exclude_none=True),
    )
    await uow.commit()
    return ContactOut.model_validate(contact)


# =============================================================================== conversations
@router.get("/conversations", response_model=Page[ConversationOut])
async def list_conversations(
    device_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[ConversationOut]:
    page = await uow.agent_conversations.paginate(
        ctx.org_id, device_id=device_id, status=status_filter, limit=limit, cursor=cursor
    )
    items = []
    for conv in page.items:
        out = ConversationOut.model_validate(conv)
        out.contact_name = conv.contact.display_name if conv.contact else None
        items.append(out)
    return Page(data=items, next_cursor=page.next_cursor, has_more=page.has_more)


@router.get("/conversations/{conversation_id}/timeline")
async def conversation_timeline(
    conversation_id: uuid.UUID, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> dict[str, Any]:
    """Ordered items: inbound message -> agent run (steps + tool calls) -> reply, as safe execution metadata."""
    conv = await uow.agent_conversations.get_for_org_or_404(conversation_id, ctx.org_id)
    messages = await uow.agent_conversations.transcript(conv)
    runs = await uow.agent_runs.list_for_conversation(conv.id)
    run_ids = [r.id for r in runs]
    steps = await uow.agent_steps.list_for_runs(run_ids)
    calls = await uow.agent_tool_calls.list_for_runs(run_ids)
    by_trigger: dict[uuid.UUID, dict[str, Any]] = {}
    orphans: list[dict[str, Any]] = []
    for run in runs:
        item = {
            "type": "agent_run",
            "run": RunOut.model_validate(run).model_dump(mode="json"),
            "steps": [StepOut.model_validate(s).model_dump(mode="json") for s in steps if s.run_id == run.id],
            "tool_calls": [ToolCallOut.model_validate(c).model_dump(mode="json") for c in calls if c.run_id == run.id],
        }
        if run.trigger_message_id:
            by_trigger[run.trigger_message_id] = item
        else:
            orphans.append(item)
    items: list[dict[str, Any]] = []
    for m in messages:
        items.append(
            {
                "type": "message",
                "message": {
                    "id": str(m.id),
                    "direction": m.direction,
                    "type": m.type,
                    "text": message_text(m),
                    "status": m.status,
                    "from_agent": bool(m.client_ref and m.client_ref.startswith("agent:")),
                    "created_at": m.created_at.isoformat(),
                },
            }
        )
        if m.id in by_trigger:
            items.append(by_trigger.pop(m.id))
    items += list(by_trigger.values()) + orphans
    out = ConversationOut.model_validate(conv)
    out.contact_name = conv.contact.display_name if conv.contact else None
    return {"conversation": out.model_dump(mode="json"), "items": items}


# =============================================================================== runs
@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    status_filter: str | None = Query(None, alias="status"),
    device_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[RunOut]:
    page = await uow.agent_runs.paginate(
        ctx.org_id, status=status_filter, device_id=device_id, limit=limit, cursor=cursor
    )
    return Page(
        data=[RunOut.model_validate(r) for r in page.items], next_cursor=page.next_cursor, has_more=page.has_more
    )


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> RunDetail:
    run = await uow.agent_runs.get_for_org_or_404(run_id, ctx.org_id)
    return RunDetail(
        **RunOut.model_validate(run).model_dump(),
        steps=[StepOut.model_validate(s) for s in await uow.agent_steps.list_for_runs([run.id])],
        tool_calls=[ToolCallOut.model_validate(c) for c in await uow.agent_tool_calls.list_for_runs([run.id])],
    )


# =============================================================================== tools
@router.get("/tools", response_model=list[ToolInfo])
async def list_tools(ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> list[ToolInfo]:
    config = await uow.agent_configs.get_default(ctx.org_id)
    active = set((await build_toolset(uow, ctx.org_id, config)).names())
    tools = [
        ToolInfo(
            name=t.name,
            description=t.description,
            risk_level=str(t.risk_level),
            allowed_roles=sorted(str(r) for r in t.allowed_roles),
            kind="builtin",
            available=t.is_available(),
            enabled=t.name in active,
            input_schema=t.input_schema(),
        )
        for t in BUILTIN_BY_NAME.values()
    ]
    for row in await uow.agent_http_tools.list_for_org(ctx.org_id):
        tools.append(
            ToolInfo(
                name=row.name,
                description=row.description,
                risk_level=str(row.risk_level),
                allowed_roles=sorted(row.allowed_roles),
                kind="http",
                available=row.enabled,
                enabled=row.name in active,
                input_schema=row.input_schema,
                http_tool_id=row.id,
            )
        )
    return tools


@router.get("/tool-calls", response_model=Page[ToolCallOut])
async def list_tool_calls(
    tool: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[ToolCallOut]:
    page = await uow.agent_tool_calls.paginate(
        ctx.org_id, tool_name=tool, status=status_filter, limit=limit, cursor=cursor
    )
    return Page(
        data=[ToolCallOut.model_validate(c) for c in page.items], next_cursor=page.next_cursor, has_more=page.has_more
    )


def _check_tool_url(url: str) -> None:
    try:
        check_url_shape(url)
    except UnsafeUrlError as exc:
        raise ValidationAppError(str(exc), code="unsafe_tool_url") from exc


def _check_schema(schema: dict[str, Any]) -> None:
    if schema.get("type", "object") != "object" or not isinstance(schema.get("properties", {}), dict):
        raise ValidationAppError("input_schema must be a JSON-schema object with 'properties'", code="invalid_schema")


@router.post("/http-tools", response_model=HttpToolCreated, status_code=status.HTTP_201_CREATED)
async def create_http_tool(
    body: HttpToolIn, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> HttpToolCreated:
    _check_tool_url(body.url)
    _check_schema(body.input_schema)
    if body.name in BUILTIN_BY_NAME or await uow.agent_http_tools.get_by_name(ctx.org_id, body.name):
        raise ConflictError(f"A tool named '{body.name}' already exists", code="tool_exists")
    row = AgentHttpTool(
        organization_id=ctx.org_id,
        name=body.name,
        description=body.description,
        input_schema=body.input_schema,
        url=body.url,
        secret=f"omtool_{secrets.token_urlsafe(32)}",
        risk_level=body.risk_level,
        allowed_roles=[r.value for r in body.allowed_roles],
        timeout_seconds=body.timeout_seconds,
        enabled=body.enabled,
    )
    uow.agent_http_tools.add(row)
    uow.audit.record(
        action="agent.http_tool.created",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="agent_http_tool",
        target_id=body.name,
        metadata={"risk": str(body.risk_level)},
    )
    await uow.commit()
    await uow.session.refresh(row)
    return HttpToolCreated.model_validate(row)


@router.patch("/http-tools/{tool_id}", response_model=HttpToolOut)
async def update_http_tool(
    tool_id: uuid.UUID, body: HttpToolUpdate, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> HttpToolOut:
    row = await uow.agent_http_tools.get_for_org_or_404(tool_id, ctx.org_id)
    changes = body.model_dump(exclude_none=True)
    if "url" in changes:
        _check_tool_url(changes["url"])
    if "input_schema" in changes:
        _check_schema(changes["input_schema"])
    if "allowed_roles" in changes:
        changes["allowed_roles"] = [ContactRole(r).value for r in changes["allowed_roles"]]
    for key, value in changes.items():
        setattr(row, key, value)
    uow.audit.record(
        action="agent.http_tool.updated",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="agent_http_tool",
        target_id=row.name,
        metadata={"fields": sorted(changes)},
    )
    await uow.commit()
    await uow.session.refresh(row)
    return HttpToolOut.model_validate(row)


@router.delete("/http-tools/{tool_id}", response_model=Ack)
async def delete_http_tool(
    tool_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    row = await uow.agent_http_tools.get_for_org_or_404(tool_id, ctx.org_id)
    await uow.agent_http_tools.delete(row)
    uow.audit.record(
        action="agent.http_tool.deleted",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="agent_http_tool",
        target_id=row.name,
    )
    await uow.commit()
    return Ack(message="Tool deleted")


# =============================================================================== approvals
@router.get("/approvals", response_model=Page[ApprovalOut])
async def list_approvals(
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[ApprovalOut]:
    await ApprovalService(uow).expire_stale(ctx.org_id)
    await uow.commit()
    page = await uow.agent_approvals.paginate(ctx.org_id, status=status_filter, limit=limit, cursor=cursor)
    return Page(
        data=[ApprovalOut.model_validate(a) for a in page.items], next_cursor=page.next_cursor, has_more=page.has_more
    )


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalDecisionOut)
async def approve(
    approval_id: uuid.UUID, ctx: OrgContext = Depends(_APPROVE), uow: UnitOfWork = Depends(get_uow)
) -> ApprovalDecisionOut:
    approval = await uow.agent_approvals.get_for_org_or_404(approval_id, ctx.org_id)
    decision = await ApprovalService(uow).approve(approval, actor=_actor(ctx))
    await uow.commit()
    if decision.executed:
        await AgentInboundService(uow).notify_requester(approval, requester_notice(decision))
    return ApprovalDecisionOut(ok=decision.ok, message=decision.message, approval=ApprovalOut.model_validate(approval))


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalDecisionOut)
async def reject(
    approval_id: uuid.UUID, ctx: OrgContext = Depends(_APPROVE), uow: UnitOfWork = Depends(get_uow)
) -> ApprovalDecisionOut:
    approval = await uow.agent_approvals.get_for_org_or_404(approval_id, ctx.org_id)
    decision = await ApprovalService(uow).reject(approval, actor=_actor(ctx))
    await uow.commit()
    if decision.ok:
        await AgentInboundService(uow).notify_requester(approval, requester_notice(decision))
    return ApprovalDecisionOut(ok=decision.ok, message=decision.message, approval=ApprovalOut.model_validate(approval))


# =============================================================================== knowledge base
@router.post("/knowledge/documents", response_model=KnowledgeDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=300),
    ctx: OrgContext = Depends(_WRITE),
    uow: UnitOfWork = Depends(get_uow),
) -> KnowledgeDocumentOut:
    data = await file.read(settings.knowledge_max_upload_bytes + 1)
    if len(data) > settings.knowledge_max_upload_bytes:
        raise ValidationAppError("File too large", code="document_too_large")
    if not data:
        raise ValidationAppError("Empty file", code="document_empty")
    mime = detect_type(file.filename, file.content_type)
    safe_name = (file.filename or "document").replace("/", "_").replace("\\", "_")[:300]
    doc = await KnowledgeService(uow).create_and_chunk(
        ctx.org_id,
        title=title or safe_name.rsplit(".", 1)[0],
        data=data,
        mime_type=mime,
        filename=safe_name,
        source="upload",
        created_by=ctx.actor_user_id,
    )
    uow.audit.record(
        action="agent.knowledge.uploaded",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="knowledge_document",
        target_id=str(doc.id),
        metadata={"title": doc.title},
    )
    await uow.commit()
    if doc.status == "processing":
        jobs.enqueue("embed_document", document_id=str(doc.id))
    return KnowledgeDocumentOut.model_validate(doc)


@router.get("/knowledge/documents", response_model=Page[KnowledgeDocumentOut])
async def list_documents(
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> Page[KnowledgeDocumentOut]:
    page = await uow.knowledge_documents.paginate(ctx.org_id, limit=limit, cursor=cursor)
    return Page(
        data=[KnowledgeDocumentOut.model_validate(d) for d in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.delete("/knowledge/documents/{document_id}", response_model=Ack)
async def delete_document(
    document_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    doc = await uow.knowledge_documents.get_for_org_or_404(document_id, ctx.org_id)
    await uow.knowledge_documents.delete(doc)  # chunks cascade
    uow.audit.record(
        action="agent.knowledge.deleted",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="knowledge_document",
        target_id=str(document_id),
        metadata={"title": doc.title},
    )
    await uow.commit()
    return Ack(message="Document deleted")


@router.post("/knowledge/search")
async def search_knowledge(
    body: KnowledgeSearchIn, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> dict[str, Any]:
    hits = await KnowledgeService(uow).search(
        ctx.org_id, body.query, top_k=body.top_k, min_similarity=body.min_similarity
    )
    return {"query": body.query, "results": [h.as_dict() for h in hits]}


# =============================================================================== stats
@router.get("/stats")
async def stats(
    hours: int = Query(24, ge=1, le=720), ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(hours=hours)
    base = [AgentRun.organization_id == ctx.org_id, AgentRun.started_at >= since]
    session = uow.session
    totals = (
        await session.execute(
            select(
                func.count(AgentRun.id),
                func.coalesce(func.sum(AgentRun.input_tokens), 0),
                func.coalesce(func.sum(AgentRun.output_tokens), 0),
                func.coalesce(func.sum(AgentRun.estimated_cost), 0),
                func.avg(AgentRun.latency_ms),
                func.sum(case((AgentRun.status == "failed", 1), else_=0)),
                func.count(func.distinct(AgentRun.contact_id)),
            ).where(*base)
        )
    ).one()
    by_status = dict(
        (await session.execute(select(AgentRun.status, func.count()).where(*base).group_by(AgentRun.status))).all()
    )
    by_model = [
        {"provider": p, "model": m, "runs": n, "total_tokens": int(t or 0), "estimated_cost": float(c or 0)}
        for p, m, n, t, c in (
            await session.execute(
                select(
                    AgentRun.provider,
                    AgentRun.model,
                    func.count(),
                    func.sum(AgentRun.total_tokens),
                    func.sum(AgentRun.estimated_cost),
                )
                .where(*base)
                .group_by(AgentRun.provider, AgentRun.model)
            )
        ).all()
    ]
    tools = [
        {"tool": name, "calls": n, "failures": int(f or 0)}
        for name, n, f in (
            await session.execute(
                select(
                    AgentToolCall.tool_name,
                    func.count(),
                    func.sum(case((AgentToolCall.status.in_(["failed", "timeout", "invalid"]), 1), else_=0)),
                )
                .where(AgentToolCall.organization_id == ctx.org_id, AgentToolCall.created_at >= since)
                .group_by(AgentToolCall.tool_name)
            )
        ).all()
    ]
    bucket = func.date_trunc("hour" if hours <= 48 else "day", AgentRun.started_at)
    series = [
        {
            "bucket": b.isoformat(),
            "runs": n,
            "tokens": int(t or 0),
            "cost": float(c or 0),
            "errors": int(e or 0),
            "avg_latency_ms": int(lat) if lat else None,
        }
        for b, n, t, c, e, lat in (
            await session.execute(
                select(
                    bucket,
                    func.count(),
                    func.sum(AgentRun.total_tokens),
                    func.sum(AgentRun.estimated_cost),
                    func.sum(case((AgentRun.status == "failed", 1), else_=0)),
                    func.avg(AgentRun.latency_ms),
                )
                .where(*base)
                .group_by(bucket)
                .order_by(bucket)
            )
        ).all()
    ]
    pending = await session.scalar(
        select(func.count(AgentApproval.id)).where(
            AgentApproval.organization_id == ctx.org_id, AgentApproval.status == ApprovalStatus.PENDING
        )
    )
    return {
        "window_hours": hours,
        "runs": totals[0],
        "contacts": totals[6],
        "input_tokens": int(totals[1]),
        "output_tokens": int(totals[2]),
        "total_tokens": int(totals[1]) + int(totals[2]),
        "estimated_cost": round(float(totals[3]), 6),
        "avg_latency_ms": int(totals[4]) if totals[4] else None,
        "errors": int(totals[5] or 0),
        "pending_approvals": int(pending or 0),
        "runs_by_status": by_status,
        "by_model": by_model,
        "tools": tools,
        "series": series,
    }
