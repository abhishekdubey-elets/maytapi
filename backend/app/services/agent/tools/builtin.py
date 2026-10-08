"""Built-in agent tools.

Read-only:        knowledge_search, read_document, calculator, current_datetime, contact_profile, web_search
Low-risk write:   save_memory, request_human (pauses the agent and alerts the team)
High-risk write:  send_whatsapp_message (operators only, always needs human approval)
"""

from __future__ import annotations

import ast
import math
import operator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, Field

from app.core.config import settings
from app.domain.enums import ContactRole, EventType, ToolRisk
from app.domain.permissions import Permission
from app.services.agent.tools.base import ApprovalPreview, Tool, ToolContext, ToolResult

# ============================================================================ knowledge


class KnowledgeSearchInput(BaseModel):
    query: str = Field(..., min_length=2, max_length=500, description="What to look for in the knowledge base")
    top_k: int = Field(5, ge=1, le=10)


class KnowledgeSearchTool(Tool):
    name = "knowledge_search"
    description = (
        "Semantic search over the business's knowledge base (uploaded documents: FAQs, policies, product info). "
        "Returns relevant passages with document titles. Use it before answering business questions."
    )
    input_model = KnowledgeSearchInput
    allowed_roles = frozenset({ContactRole.CUSTOMER, ContactRole.OPERATOR, ContactRole.EMPLOYEE})
    required_permissions = frozenset({Permission.AGENT_READ})

    async def execute(self, args: KnowledgeSearchInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.agent.knowledge import KnowledgeService

        hits = await KnowledgeService(ctx.uow).search(ctx.org_id, args.query, top_k=args.top_k)
        return ToolResult(
            ok=True,
            summary=f"Retrieved {len(hits)} passage(s)",
            data=[
                {"document": h.document_title, "similarity": round(h.similarity, 3), "text": h.content} for h in hits
            ],
        )


class ReadDocumentInput(BaseModel):
    title: str = Field(..., min_length=2, max_length=200, description="Full or partial document title (or file name)")
    query: str | None = Field(
        None, max_length=200, description="Topic to focus on in a long document, e.g. 'artificial intelligence'"
    )


class ReadDocumentTool(Tool):
    name = "read_document"
    description = (
        "Read a knowledge-base document by (partial) title, e.g. to summarize it. Long documents are truncated."
    )
    input_model = ReadDocumentInput
    allowed_roles = frozenset({ContactRole.CUSTOMER, ContactRole.OPERATOR, ContactRole.EMPLOYEE})
    required_permissions = frozenset({Permission.AGENT_READ})

    async def execute(self, args: ReadDocumentInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        docs = await ctx.uow.knowledge_documents.find_by_title(ctx.org_id, args.title)
        if not docs:
            available = await ctx.uow.knowledge_documents.list_titles(ctx.org_id)
            return ToolResult(
                ok=True,
                summary="No matching document",
                data={"found": False, "available_documents": available},
            )
        doc = docs[0]
        chunks = await ctx.uow.knowledge_chunks.list_for_document(doc.id)
        if args.query:
            # Keep the passages that mention the topic (in document order), so long documents aren't cut off
            # before the part the user asked about.
            terms = [t for t in args.query.lower().split() if len(t) > 2] or [args.query.lower()]
            ranked = sorted(range(len(chunks)), key=lambda i: -sum(chunks[i].content.lower().count(t) for t in terms))
            keep = {i for i in ranked if any(t in chunks[i].content.lower() for t in terms)}
            if keep:
                chunks = [c for i, c in enumerate(chunks) if i in keep]
        text, size = [], 0
        for chunk in chunks:
            if size + len(chunk.content) > 12_000:
                break
            text.append(chunk.content)
            size += len(chunk.content)
        return ToolResult(
            ok=True,
            summary=f"Read document '{doc.title}'",
            data={
                "found": True,
                "title": doc.title,
                "other_matches": [d.title for d in docs[1:]],
                "focused_on": args.query,
                "truncated": len(text) < len(chunks),
                "text": "\n".join(text),
            },
        )


# ============================================================================ utilities

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS: dict[str, Any] = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "floor": math.floor,
    "ceil": math.ceil,
}
_CONSTS = {"pi": math.pi, "e": math.e}


class CalculationError(ValueError):
    pass


def safe_eval(expression: str) -> float | int:
    """Whitelisted AST arithmetic evaluator - never ``eval``."""
    if len(expression) > 200:
        raise CalculationError("expression too long")
    try:
        tree = ast.parse(expression.replace("^", "**"), mode="eval")
    except SyntaxError as exc:
        raise CalculationError("invalid expression") from exc
    return _eval(tree.body)


def _eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise CalculationError("exponent too large")
        try:
            return _BIN[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise CalculationError("division by zero") from exc
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCS
        and not node.keywords
        and len(node.args) <= 5
    ):
        try:
            return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
        except (ValueError, TypeError) as exc:
            raise CalculationError(f"invalid arguments for {node.func.id}") from exc
    raise CalculationError("unsupported syntax")


class CalculatorInput(BaseModel):
    expression: str = Field(..., max_length=200, description="Arithmetic expression, e.g. '(1200*0.18)+sqrt(16)'")


class CalculatorTool(Tool):
    name = "calculator"
    description = "Evaluate an arithmetic expression exactly (prices, totals, percentages)."
    input_model = CalculatorInput
    allowed_roles = frozenset({ContactRole.CUSTOMER, ContactRole.OPERATOR, ContactRole.EMPLOYEE})

    async def execute(self, args: CalculatorInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        try:
            value = safe_eval(args.expression)
        except CalculationError as exc:
            return ToolResult(ok=False, error=f"Could not calculate: {exc}")
        if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
            value = int(value)
        return ToolResult(
            ok=True,
            untrusted=False,
            summary="Calculated expression",
            data={"expression": args.expression, "result": value},
        )


class DateTimeInput(BaseModel):
    timezone: str = Field("UTC", max_length=64, description="IANA timezone, e.g. 'Asia/Kolkata'")


class CurrentDateTimeTool(Tool):
    name = "current_datetime"
    description = "Get the current date, time and weekday in a timezone."
    input_model = DateTimeInput
    allowed_roles = frozenset({ContactRole.CUSTOMER, ContactRole.OPERATOR, ContactRole.EMPLOYEE})

    async def execute(self, args: DateTimeInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        try:
            tz = ZoneInfo(args.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return ToolResult(ok=False, error=f"Unknown timezone '{args.timezone}'.")
        now = datetime.now(UTC).astimezone(tz)
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Current time in {args.timezone}",
            data={
                "timezone": args.timezone,
                "iso": now.isoformat(timespec="seconds"),
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M"),
                "weekday": now.strftime("%A"),
            },
        )


# ============================================================================ contact


class EmptyInput(BaseModel):
    pass


class ContactProfileTool(Tool):
    name = "contact_profile"
    description = "Look up what is known about the person you are chatting with (name, first contact, saved notes)."
    input_model = EmptyInput

    async def execute(self, args: EmptyInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        if ctx.contact is None:
            return ToolResult(ok=True, untrusted=False, summary="No contact (playground)", data={"known": False})
        memories = await ctx.uow.agent_memories.list_for_contact(ctx.contact.id, limit=10)
        return ToolResult(
            ok=True,
            summary="Looked up contact profile",
            data={
                "name": ctx.contact.display_name,
                "first_contact": ctx.contact.created_at.date().isoformat() if ctx.contact.created_at else None,
                "notes": [m.content for m in memories],
            },
        )


class SaveMemoryInput(BaseModel):
    content: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="A durable fact or preference the contact shared, written in third person",
    )
    kind: Literal["fact", "preference"] = "fact"


class SaveMemoryTool(Tool):
    name = "save_memory"
    description = (
        "Remember a durable fact or preference the contact explicitly shared (e.g. 'Prefers delivery after 6pm'). "
        "Never store passwords, card numbers, OTPs or other secrets."
    )
    input_model = SaveMemoryInput
    risk_level = ToolRisk.LOW_RISK_WRITE

    async def execute(self, args: SaveMemoryInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.agent.memory import MemoryService

        if ctx.contact is None:
            return ToolResult(ok=False, error="Memory is only available in real conversations.")
        mem = await MemoryService(ctx.uow).add(
            ctx.org_id,
            ctx.contact.id,
            args.content,
            kind=args.kind,
            conversation_id=ctx.conversation_id,
            importance=0.7,
        )
        return ToolResult(
            ok=True,
            untrusted=False,
            summary="Saved memory" if mem else "Memory already known",
            data={"saved": mem is not None},
        )


class RequestHumanInput(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300, description="Why a human should take over")


class RequestHumanTool(Tool):
    name = "request_human"
    description = (
        "Hand the conversation to a human team member when the contact asks for a person, is upset, or the "
        "request is outside what you can do. The assistant stops replying in this chat until the team resumes it."
    )
    input_model = RequestHumanInput
    risk_level = ToolRisk.LOW_RISK_WRITE

    async def execute(self, args: RequestHumanInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.webhook_service import WebhookService

        if ctx.contact is None:
            return ToolResult(
                ok=True, untrusted=False, summary="Handoff (playground - no effect)", data={"paused": False}
            )
        ctx.contact.paused_until = datetime.now(UTC) + timedelta(days=7)
        ctx.contact.pause_reason = f"handoff: {args.reason}"[:200]
        await WebhookService(ctx.uow).record_event(
            organization_id=ctx.org_id,
            event_type=EventType.AGENT_HANDOFF,
            device_id=ctx.device_id,
            data={"contact_jid": ctx.contact.jid, "contact_name": ctx.contact.display_name, "reason": args.reason},
        )
        ctx.extras["handoff"] = True
        return ToolResult(ok=True, untrusted=False, summary="Handed off to a human", data={"paused": True})


# ============================================================================ web


class WebSearchInput(BaseModel):
    query: str = Field(..., min_length=2, max_length=300)
    max_results: int = Field(5, ge=1, le=8)


class WebSearchTool(Tool):
    name = "web_search"
    description = "Search the public web for current information. Results are third-party and may be wrong."
    input_model = WebSearchInput
    default_enabled = False  # orgs opt in via enabled_tools

    def is_available(self) -> bool:
        return settings.web_search_provider == "tavily" and bool(settings.tavily_api_key)

    async def execute(self, args: WebSearchInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
                json={"query": args.query, "max_results": args.max_results, "search_depth": "basic"},
            )
        if resp.status_code >= 400:
            return ToolResult(ok=False, error="Web search is temporarily unavailable.")
        results = [
            {"title": r.get("title"), "url": r.get("url"), "snippet": (r.get("content") or "")[:800]}
            for r in resp.json().get("results", [])
        ]
        return ToolResult(ok=True, data=results, summary=f"Found {len(results)} web result(s)")


# ============================================================================ messaging (high risk)


class SendWhatsAppInput(BaseModel):
    to: str = Field(..., min_length=6, max_length=64, description="Phone number in international format, digits only")
    text: str = Field(..., min_length=1, max_length=2000)


class SendWhatsAppMessageTool(Tool):
    name = "send_whatsapp_message"
    description = "Send a WhatsApp text from this business number to another phone number."
    input_model = SendWhatsAppInput
    risk_level = ToolRisk.HIGH_RISK_WRITE
    allowed_roles = frozenset({ContactRole.OPERATOR})

    async def preview(self, args: SendWhatsAppInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        snippet = args.text if len(args.text) <= 160 else args.text[:157] + "..."
        return ApprovalPreview(
            summary=f'Send a WhatsApp message to +{args.to.lstrip("+")}: "{snippet}"',
            impact={"recipient": args.to, "characters": len(args.text)},
        )

    async def execute(self, args: SendWhatsAppInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.schemas.message import SendMessageRequest
        from app.services.message_service import MessageService

        if ctx.device_id is None:
            return ToolResult(ok=False, error="No WhatsApp device is attached to this conversation.")
        ref = f"agent-tool:{ctx.extras.get('approval_id') or ctx.run_id}"
        accepted = await MessageService(ctx.uow).send_text(
            ctx.org_id, SendMessageRequest(device_id=ctx.device_id, to=args.to, text=args.text), client_ref=ref
        )
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Sent WhatsApp message to +{args.to.lstrip('+')}",
            data={"message_id": str(accepted.message_id), "status": str(accepted.status)},
        )


BUILTIN_TOOLS: list[Tool] = [
    KnowledgeSearchTool(),
    ReadDocumentTool(),
    CalculatorTool(),
    CurrentDateTimeTool(),
    ContactProfileTool(),
    SaveMemoryTool(),
    RequestHumanTool(),
    WebSearchTool(),
    SendWhatsAppMessageTool(),
]
