"""AI employee product tools: thin adapters over EXISTING OpenMaytapi services and repositories.

No business logic is re-implemented here. Each tool validates its input, calls the service the REST API
uses, and returns a compact, model-friendly result. ``required_permissions`` mirrors the equivalent route's
``require_any``/``require_permission``, so the agent can never exceed the acting user's dashboard rights.
Domain rule violations (``AppError``, e.g. "Cannot pause a completed job") surface to the user verbatim.

Risk tiers: read-only -> run; low-risk write -> run (approval under the org's strict policy);
high-risk / critical -> human approval via WhatsApp buttons, with a side-effect-free ``preview``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.errors import AppError, NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.domain.enums import (
    ApprovalStatus,
    BulkJobStatus,
    ContactRole,
    DeviceStatus,
    MessageDirection,
    ToolRisk,
    WebhookDeliveryStatus,
)
from app.domain.permissions import Permission
from app.models.device import Device
from app.services.agent.tools.base import ApprovalPreview, Tool, ToolContext, ToolResult

_EMPLOYEE = frozenset({ContactRole.EMPLOYEE})
logger = get_logger("employee.tools")


class EmployeeTool(Tool):
    allowed_roles = _EMPLOYEE


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="minutes") if dt else None


def _local(dt: datetime | None, tz_name: str | None = None) -> str | None:
    """Message time in the user's timezone, e.g. '2026-10-07 14:54 IST' - no conversion left to the model."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from app.core.config import settings

    if dt is None:
        return None
    try:
        tz = ZoneInfo(tz_name or settings.employee_default_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(settings.employee_default_timezone)
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M %Z")


async def _resolve_device(ctx: ToolContext, device: str | None, *, connected: bool = False) -> Device:
    """Find an org device by id or (partial) name; with one candidate, ``device`` may be omitted."""
    devices = await ctx.uow.devices.list_for_org(ctx.org_id)
    if connected:
        devices = [d for d in devices if d.status == DeviceStatus.CONNECTED]
    if device:
        try:
            wanted = uuid.UUID(device)
            devices = [d for d in devices if d.id == wanted]
        except ValueError:
            needle = device.lower()
            devices = [d for d in devices if needle in d.name.lower() or (d.phone_number or "").endswith(needle)]
    if not devices:
        raise NotFoundError("No matching device" + (" that is connected" if connected else ""))
    if len(devices) > 1:
        names = ", ".join(f"'{d.name}'" for d in devices[:6])
        raise ValidationAppError(f"Which device? Candidates: {names}")
    return devices[0]


# ============================================================================ read-only


class Empty(BaseModel):
    pass


class ListDevicesTool(EmployeeTool):
    name = "list_devices"
    description = "List the organization's WhatsApp devices with connection status, phone number and last activity."
    input_model = Empty
    required_permissions = frozenset({Permission.DEVICES_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        devices = await ctx.uow.devices.list_for_org(ctx.org_id)
        rows = [
            {
                "id": str(d.id),
                "name": d.name,
                "status": d.status,
                "phone": d.phone_number,
                "last_seen": _iso(d.last_seen_at),
            }
            for d in devices
        ]
        connected = sum(1 for d in devices if d.status == DeviceStatus.CONNECTED)
        return ToolResult(
            ok=True,
            data={"devices": rows, "connected": connected, "total": len(rows)},
            summary=f"Listed {len(rows)} device(s), {connected} connected",
        )


class MessagingOverviewTool(EmployeeTool):
    name = "messaging_overview"
    description = (
        "Today's and this month's messaging KPIs: messages sent/received, active devices, webhook deliveries, "
        "API requests and error rate."
    )
    input_model = Empty
    required_permissions = frozenset({Permission.ANALYTICS_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.analytics_service import AnalyticsService

        overview = await AnalyticsService(ctx.uow).overview(ctx.org_id)
        return ToolResult(ok=True, data=overview.model_dump(mode="json"), summary="Fetched messaging overview")


class UsageSummaryTool(EmployeeTool):
    name = "usage_summary"
    description = "Current billing-period usage against the plan's limits (messages, devices, storage...)."
    input_model = Empty
    required_permissions = frozenset({Permission.USAGE_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.analytics_service import AnalyticsService

        usage = await AnalyticsService(ctx.uow).usage(ctx.org_id)
        return ToolResult(ok=True, data=usage.model_dump(mode="json"), summary="Fetched usage summary")


class SearchMessagesInput(BaseModel):
    person: str | None = Field(
        None,
        max_length=120,
        description="Contact name or phone. Returns ONLY that person's messages: their private chat, plus what they "
        "wrote in groups. With direction=inbound: what they sent; outbound: what was sent to them.",
    )
    query: str | None = Field(None, max_length=200, description="Text to search for in message bodies")
    direction: Literal["inbound", "outbound"] | None = None
    period: Literal["today", "yesterday", "last_7_days", "last_30_days"] | None = Field(
        None, description="Calendar period in `timezone` (preferred for 'today'/'yesterday'); overrides since_hours"
    )
    timezone: str | None = Field(None, max_length=64, description="IANA timezone for period (default: org's)")
    since_hours: int = Field(24, ge=1, le=24 * 365, description="Look-back window in hours (max 1 year)")
    device: str | None = Field(None, max_length=120, description="Device name or id")
    status: Literal["queued", "sent", "delivered", "read", "failed", "received"] | None = None
    chat_type: Literal["private", "group"] | None = Field(None, description="Only private chats or only groups")
    group: str | None = Field(None, max_length=120, description="Group name (partial) or id - implies chat_type=group")
    limit: int = Field(10, ge=1, le=25)


async def _find_person(
    ctx: ToolContext, needle: str, device_id: uuid.UUID | None = None
) -> tuple[list[str], list[str], dict[str, str]]:
    """Resolve a person by name or number from BOTH the phone's contacts (saved names like "Brother", profile names)
    and the stored chats -> (private chat jids, group participant ids, jid -> display name)."""
    private, participants, names = await ctx.uow.messages.find_person(ctx.org_id, needle, device_id=device_id)
    private, participants = list(private), list(participants)
    for c in await ctx.uow.device_contacts.search(ctx.org_id, needle, device_id=device_id):
        label = c.saved_name or c.push_name or c.jid
        for jid in (c.jid, c.lid):
            if jid:
                names[jid] = label  # the phone's saved name wins
                if jid not in private:
                    private.append(jid)
                if jid not in participants:
                    participants.append(jid)
    return private, participants, names


async def _group_names(ctx: ToolContext, devices: list[Device]) -> dict[str, str]:
    """Group jid -> subject for the given (connected) devices, via the bridge. Best effort: {} on failure."""
    from app.infra.bridge import get_bridge_client

    names: dict[str, str] = {}
    for device in devices:
        if device.status != DeviceStatus.CONNECTED:
            continue
        try:
            for g in await get_bridge_client().list_groups(device.id):
                names[g["id"]] = g.get("subject") or g["id"]
        except Exception as exc:  # bridge down or slow: fall back to "group chat" labels
            logger.info("employee_group_names_unavailable", device_id=str(device.id), error=str(exc))
    return names


def _chat_label(jid: str | None, groups: dict[str, str] | None = None, name: str | None = None) -> str:
    """Human-readable chat: '+91 98xxx (person)' / 'group' instead of raw WhatsApp JIDs."""
    if not jid:
        return "unknown"
    local, _, server = jid.partition("@")
    if server == "g.us":
        name = (groups or {}).get(jid) or name
        return f"group: {name}" if name else "group chat"
    if server in ("s.whatsapp.net", "c.us"):
        number = f"+{local.split(':')[0]}"
        return f"{name} ({number})" if name else number
    if server == "lid":
        return name or "contact (hidden number)"
    return jid


class SearchMessagesTool(EmployeeTool):
    name = "search_messages"
    description = (
        "Search sent/received WhatsApp chat messages by text, direction, status, device and time window. "
        "Outbound = sent by this org's WhatsApp numbers: via the platform/API, from the phone itself (sent_via=phone) "
        "or imported chat history (sent_via=history) - the last two only for devices that mirror their WhatsApp. "
        "Includes group chats (chat='group: <name>', "
        "sender = who wrote it); filter with chat_type or group. WhatsApp Status stories are excluded."
    )
    input_model = SearchMessagesInput
    required_permissions = frozenset({Permission.MESSAGES_READ})

    async def execute(self, args: SearchMessagesInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.domain.enums import MessageStatus

        device = await _resolve_device(ctx, args.device) if args.device else None
        devices = [device] if device else await ctx.uow.devices.list_for_org(ctx.org_id)
        groups = await _group_names(ctx, devices)
        person = None
        matched: dict[str, str] = {}
        if args.person:
            private_jids, participants, matched = await _find_person(
                ctx, args.person, device_id=device.id if device else None
            )
            if not private_jids and not participants:
                return ToolResult(ok=False, error=f"No contact matching '{args.person}' in the stored messages")
            person = (private_jids, participants)
        if args.period:
            since, until, _tz = _window(args.period, args.timezone)
        else:
            since, until = datetime.now(UTC) - timedelta(hours=args.since_hours), None
        chat_jids = None
        if args.group:
            needle = args.group.lower()
            chat_jids = [jid for jid, name in groups.items() if needle in name.lower() or needle in jid]
            if not chat_jids:
                return ToolResult(ok=False, error=f"No group matching '{args.group}' on a connected device")
        page = await ctx.uow.messages.paginate(
            ctx.org_id,
            limit=args.limit,
            device_id=device.id if device else None,
            direction=MessageDirection(args.direction) if args.direction else None,
            status=MessageStatus(args.status) if args.status else None,
            since=since,
            until=until,
            search=args.query,
            exclude_broadcasts=True,
            person=person,
            chat_kind="group" if args.group else args.chat_type,
            chat_jids=chat_jids,
        )
        contact_names = await ctx.uow.device_contacts.names_for(
            ctx.org_id,
            [m.chat_jid for m in page.items] + [(m.payload or {}).get("participant") for m in page.items],
        )
        rows = []
        for m in page.items:
            payload = m.payload or {}
            is_group = (m.chat_jid or "").endswith("@g.us")
            row = {
                "id": str(m.id),
                "direction": m.direction,
                "sent_via": (payload.get("origin") or "platform") if m.direction == "outbound" else None,
                "imported": payload.get("origin") == "history" or None,
                "chat": _chat_label(m.chat_jid, groups, contact_names.get(m.chat_jid) or payload.get("chat_name")),
                "type": m.type,
                "status": m.status,
                "text": str(payload.get("text") or payload.get("caption") or "")[:300]
                or f"(no text - {m.type} message)",
                "error": m.error,
                "at": _local(m.created_at, args.timezone),
            }
            if is_group and m.direction == "inbound":
                # Who said it inside the group: display name, else the sender's number.
                row["sender"] = (
                    contact_names.get(payload.get("participant") or "")
                    or payload.get("push_name")
                    or _chat_label(payload.get("participant"))
                )
            rows.append(row)
        data: dict[str, Any] = {"messages": rows, "more": page.has_more}
        if args.person:
            data["person_matches"] = sorted({_chat_label(k, None, v) if "@" in k else v for k, v in matched.items()})
        if args.period:
            data["window"] = {"period": args.period, "from": _iso(since), "to": _iso(until)}
        return ToolResult(ok=True, data=data, summary=f"Found {len(rows)} message(s)")


class ChatActivityInput(BaseModel):
    period: Literal["today", "yesterday", "last_7_days", "last_30_days"] = "today"
    timezone: str | None = Field(None, max_length=64, description="IANA timezone, e.g. Asia/Kolkata (default: org's)")
    device: str | None = Field(None, max_length=120, description="Device name or id (default: all devices)")


def _window(period: str, tz_name: str | None) -> tuple[datetime, datetime, str]:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from app.core.config import settings

    try:
        tz = ZoneInfo(tz_name or settings.employee_default_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(settings.employee_default_timezone)
    now = datetime.now(tz)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = {
        "today": (midnight, now),
        "yesterday": (midnight - timedelta(days=1), midnight),
        "last_7_days": (midnight - timedelta(days=6), now),
        "last_30_days": (midnight - timedelta(days=29), now),
    }[period]
    return start, end, str(tz)


class ChatActivityTool(EmployeeTool):
    name = "chat_activity"
    description = (
        "COUNT who messaged / was messaged in a period (today, yesterday, last 7/30 days) in a timezone: number of "
        "distinct people who texted (private chats), active groups and their senders, totals in/out, top chats. "
        "Use this for 'how many people texted me', 'who messaged today', 'busiest chats'."
    )
    input_model = ChatActivityInput
    required_permissions = frozenset({Permission.MESSAGES_READ})

    async def execute(self, args: ChatActivityInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from sqlalchemy import select

        from app.models.message import Message

        start, end, tz = _window(args.period, args.timezone)
        device = await _resolve_device(ctx, args.device) if args.device else None
        stmt = select(Message.chat_jid, Message.direction, Message.payload).where(
            Message.organization_id == ctx.org_id,
            Message.created_at >= start,
            Message.created_at < end,
            ~Message.chat_jid.like("%@broadcast"),
            ~Message.chat_jid.like("%@newsletter"),
        )
        if device is not None:
            stmt = stmt.where(Message.device_id == device.id)
        rows = (await ctx.uow.session.execute(stmt.limit(50_000))).all()
        devices = [device] if device else await ctx.uow.devices.list_for_org(ctx.org_id)
        groups = await _group_names(ctx, devices)

        people: dict[str, dict[str, Any]] = {}
        group_stats: dict[str, dict[str, Any]] = {}
        inbound = outbound = 0
        for chat_jid, direction, payload in rows:
            payload = payload or {}
            if direction == "inbound":
                inbound += 1
            else:
                outbound += 1
            if (chat_jid or "").endswith("@g.us"):
                g = group_stats.setdefault(chat_jid, {"messages": 0, "senders": set()})
                g["messages"] += 1
                if direction == "inbound":
                    g["senders"].add(payload.get("participant") or payload.get("push_name") or "?")
                g.setdefault("name", payload.get("chat_name"))
            elif direction == "inbound":
                p = people.setdefault(chat_jid, {"messages": 0, "name": None})
                p["messages"] += 1
                p["name"] = p["name"] or payload.get("chat_name") or payload.get("push_name")
        top_people = sorted(people.items(), key=lambda kv: -kv[1]["messages"])[:10]
        saved = await ctx.uow.device_contacts.names_for(ctx.org_id, [jid for jid, _ in top_people])
        for jid, info in top_people:
            info["name"] = saved.get(jid) or info["name"]
        top_groups = sorted(group_stats.items(), key=lambda kv: -kv[1]["messages"])[:10]
        data = {
            "period": args.period,
            "timezone": tz,
            "from": start.isoformat(timespec="minutes"),
            "to": end.isoformat(timespec="minutes"),
            "device": device.name if device else "all devices",
            "people_who_texted_privately": len(people),
            "group_chats_active": len(group_stats),
            "distinct_group_senders": len({s for g in group_stats.values() for s in g["senders"]}),
            "messages_received": inbound,
            "messages_sent": outbound,
            "top_people": [
                {"chat": _chat_label(jid, None, info["name"]), "messages": info["messages"]} for jid, info in top_people
            ],
            "top_groups": [
                {
                    "chat": _chat_label(jid, groups, info.get("name")),
                    "messages": info["messages"],
                    "senders": len(info["senders"]),
                }
                for jid, info in top_groups
            ],
        }
        return ToolResult(
            ok=True,
            data=data,
            summary=f"{len(people)} people texted privately, {len(group_stats)} active group(s) ({args.period}, {tz})",
        )


class SaveContactInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Name to remember, e.g. 'Brother'")
    phone: str = Field(..., min_length=8, max_length=20, description="Number the USER gave, international format")
    device: str | None = Field(None, max_length=120, description="Device name/id (optional if only one)")


class SaveContactTool(EmployeeTool):
    name = "save_contact"
    description = (
        "Remember a contact name -> phone number (like saving it in the phone), so later 'send Brother ...' or "
        "'Brother's messages' work. Only with a number the user typed - never a guessed one."
    )
    input_model = SaveContactInput
    risk_level = ToolRisk.LOW_RISK_WRITE
    required_permissions = frozenset({Permission.MESSAGES_SEND})

    async def execute(self, args: SaveContactInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        digits = "".join(ch for ch in args.phone if ch.isdigit())
        if not 8 <= len(digits) <= 15:
            return ToolResult(ok=False, error="That doesn't look like an international phone number.")
        device = await _resolve_device(ctx, args.device)
        await ctx.uow.device_contacts.upsert_many(
            ctx.org_id,
            device.id,
            [{"jid": f"{digits}@s.whatsapp.net", "phone": digits, "saved_name": args.name.strip()}],
        )
        ctx.uow.audit.record(
            action="device.contact.saved",
            organization_id=ctx.org_id,
            actor_user_id=ctx.actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"name": args.name.strip(), "via": "ai_employee"},
        )
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Saved '{args.name.strip()}' as +{digits} on {device.name}",
            data={"name": args.name.strip(), "phone": f"+{digits}", "device": device.name},
        )


class ListGroupsInput(BaseModel):
    device: str | None = Field(None, max_length=120, description="Device name or id (default: all connected)")


class ListGroupsTool(EmployeeTool):
    name = "list_groups"
    description = "List the WhatsApp groups this organization's connected devices are in, with member counts."
    input_model = ListGroupsInput
    required_permissions = frozenset({Permission.MESSAGES_READ})

    async def execute(self, args: ListGroupsInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.infra.bridge import get_bridge_client

        if args.device:
            devices = [await _resolve_device(ctx, args.device, connected=True)]
        else:
            devices = [d for d in await ctx.uow.devices.list_for_org(ctx.org_id) if d.status == DeviceStatus.CONNECTED]
        rows = []
        for d in devices:
            for g in await get_bridge_client().list_groups(d.id):
                rows.append({"group": g.get("subject") or g["id"], "members": g.get("size"), "device": d.name})
        rows.sort(key=lambda r: (r["device"], str(r["group"]).lower()))
        return ToolResult(
            ok=True,
            data={"groups": rows[:100], "total": len(rows)},
            summary=f"Listed {len(rows)} group(s) on {len(devices)} connected device(s)",
        )


class ListBulkJobsInput(BaseModel):
    status: Literal["pending", "running", "paused", "completed", "failed", "canceled"] | None = None


class ListBulkJobsTool(EmployeeTool):
    name = "list_bulk_jobs"
    description = "List bulk (campaign) jobs with status and progress (processed / succeeded / failed of total)."
    input_model = ListBulkJobsInput
    required_permissions = frozenset({Permission.BULK_READ})

    async def execute(self, args: ListBulkJobsInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.bulk_service import BulkService

        jobs = await BulkService(ctx.uow).list_jobs(ctx.org_id)
        if args.status:
            jobs = [j for j in jobs if j.status == args.status]
        rows = [
            {
                "id": str(j.id),
                "name": j.name,
                "status": j.status,
                "total": j.total,
                "processed": j.processed,
                "succeeded": j.succeeded,
                "failed": j.failed,
                "rate_per_min": j.rate_per_min,
                "started": _iso(j.started_at),
                "finished": _iso(j.finished_at),
            }
            for j in jobs[:25]
        ]
        return ToolResult(ok=True, data={"jobs": rows}, summary=f"Listed {len(rows)} bulk job(s)")


class WebhookHealthTool(EmployeeTool):
    name = "webhook_health"
    description = "Webhook endpoints (active/disabled, failure counts) and recent failed or dead-lettered deliveries."
    input_model = Empty
    required_permissions = frozenset({Permission.WEBHOOKS_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from urllib.parse import urlsplit

        endpoints = await ctx.uow.webhook_endpoints.list_for_org(ctx.org_id)
        page = await ctx.uow.webhook_deliveries.paginate_for_org(ctx.org_id, limit=100)
        bad = [d for d in page.items if d.status in (WebhookDeliveryStatus.FAILED, WebhookDeliveryStatus.DEAD)]
        host = {e.id: urlsplit(e.url).hostname for e in endpoints}
        return ToolResult(
            ok=True,
            summary=f"{len(endpoints)} endpoint(s), {len(bad)} failed/dead recent deliveries",
            data={
                "endpoints": [
                    {"id": str(e.id), "host": host[e.id], "active": e.is_active, "failure_count": e.failure_count}
                    for e in endpoints
                ],
                "failed_deliveries": [
                    {
                        "id": str(d.id),
                        "endpoint_host": host.get(d.endpoint_id),
                        "status": d.status,
                        "http_status": d.response_status,
                        "attempts": d.attempt,
                        "at": _iso(d.created_at),
                    }
                    for d in bad[:20]
                ],
            },
        )


class AuditInput(BaseModel):
    action: str | None = Field(None, max_length=80, description="Filter, e.g. 'device', 'apikey', 'agent.approval'")
    limit: int = Field(15, ge=1, le=50)


class SearchAuditLogTool(EmployeeTool):
    name = "search_audit_log"
    description = "Who did what and when: the organization's immutable audit trail, optionally filtered by action."
    input_model = AuditInput
    required_permissions = frozenset({Permission.AUDIT_READ})

    async def execute(self, args: AuditInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        page = await ctx.uow.audit.paginate(ctx.org_id, limit=args.limit, action=args.action)
        rows = [
            {
                "action": a.action,
                "actor_user_id": str(a.actor_user_id) if a.actor_user_id else None,
                "target": f"{a.target_type}:{a.target_id}" if a.target_type else None,
                "at": _iso(a.created_at),
            }
            for a in page.items
        ]
        return ToolResult(ok=True, data={"entries": rows}, summary=f"Fetched {len(rows)} audit entr(ies)")


class BillingStatusTool(EmployeeTool):
    name = "billing_status"
    description = "Current plan, subscription status, renewal date and included message quota."
    input_model = Empty
    required_permissions = frozenset({Permission.BILLING_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.billing_service import BillingService

        sub = await BillingService(ctx.uow).get_subscription(ctx.org_id)
        return ToolResult(
            ok=True,
            summary="Fetched subscription",
            data={
                "plan": sub.plan.name,
                "status": sub.status,
                "current_period_end": _iso(sub.current_period_end),
                "included_messages": sub.plan.included_messages,
                "max_devices": sub.plan.max_devices,
            },
        )


class ListTeamTool(EmployeeTool):
    name = "list_team"
    description = "Team members of the organization with their roles."
    input_model = Empty
    required_permissions = frozenset({Permission.MEMBERS_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.organization_service import OrganizationService

        members = await OrganizationService(ctx.uow).list_members(ctx.org_id)
        rows = [{"name": m.full_name, "email": m.email, "role": m.role, "status": m.status} for m in members]
        return ToolResult(ok=True, data={"members": rows}, summary=f"Listed {len(rows)} member(s)")


class CustomerAgentOverviewTool(EmployeeTool):
    name = "customer_agent_overview"
    description = (
        "Status of the customer-facing AI agent: runs and failures in the last 24h, and approvals waiting for "
        "the team (with ids for decide_customer_agent_approval)."
    )
    input_model = Empty
    required_permissions = frozenset({Permission.AGENT_READ})

    async def execute(self, args: Empty, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from sqlalchemy import func, select

        from app.models.agent import AgentRun

        since = datetime.now(UTC) - timedelta(hours=24)
        base = [AgentRun.organization_id == ctx.org_id, AgentRun.started_at >= since, AgentRun.actor_user_id.is_(None)]
        runs = await ctx.uow.session.scalar(select(func.count(AgentRun.id)).where(*base))
        failed = await ctx.uow.session.scalar(select(func.count(AgentRun.id)).where(*base, AgentRun.status == "failed"))
        page = await ctx.uow.agent_approvals.paginate(ctx.org_id, status=ApprovalStatus.PENDING, limit=20)
        pending = [
            {"id": str(a.id), "tool": a.tool_name, "summary": a.summary, "requested": _iso(a.created_at)}
            for a in page.items
            if a.actor_user_id is None
        ]
        return ToolResult(
            ok=True,
            summary=f"{runs} customer-agent run(s), {len(pending)} approval(s) pending",
            data={"runs_24h": runs, "failed_24h": failed, "pending_approvals": pending},
        )


# ============================================================================ low-risk writes


class DeviceInput(BaseModel):
    device: str = Field(..., min_length=1, max_length=120, description="Device name or id")


class ReconnectDeviceTool(EmployeeTool):
    name = "reconnect_device"
    description = "Ask the WhatsApp bridge to reconnect a device's session (safe; no messages are sent)."
    input_model = DeviceInput
    risk_level = ToolRisk.LOW_RISK_WRITE
    required_permissions = frozenset({Permission.DEVICES_WRITE})

    async def execute(self, args: DeviceInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.device_service import DeviceService

        device = await _resolve_device(ctx, args.device)
        await DeviceService(ctx.uow).reconnect(device, actor_user_id=ctx.actor_user_id, via="ai_employee")
        await ctx.uow.commit()
        return ToolResult(
            ok=True, untrusted=False, summary=f"Reconnect requested for '{device.name}'", data={"device": device.name}
        )


class BulkJobInput(BaseModel):
    job: str = Field(..., min_length=1, max_length=160, description="Bulk job id or (partial) name")


async def _resolve_job(ctx: ToolContext, job: str) -> Any:
    from app.services.bulk_service import BulkService

    jobs = await BulkService(ctx.uow).list_jobs(ctx.org_id)
    try:
        wanted = uuid.UUID(job)
        matches = [j for j in jobs if j.id == wanted]
    except ValueError:
        matches = [j for j in jobs if job.lower() in j.name.lower()]
    if not matches:
        raise NotFoundError("No matching bulk job")
    if len(matches) > 1:
        raise ValidationAppError("Which job? Candidates: " + ", ".join(f"'{j.name}' ({j.status})" for j in matches[:6]))
    return matches[0]


class PauseBulkJobTool(EmployeeTool):
    name = "pause_bulk_job"
    description = "Pause a pending or running bulk job (no further messages go out until resumed)."
    input_model = BulkJobInput
    risk_level = ToolRisk.LOW_RISK_WRITE
    required_permissions = frozenset({Permission.BULK_WRITE})

    async def execute(self, args: BulkJobInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.bulk_service import BulkService

        job = await BulkService(ctx.uow).pause(await _resolve_job(ctx, args.job))
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Paused bulk job '{job.name}'",
            data={"job": job.name, "status": job.status, "processed": job.processed, "total": job.total},
        )


class ReplayWebhookInput(BaseModel):
    delivery_id: str | None = Field(None, description="One delivery id; omit to replay all recent failed/dead")
    max_count: int = Field(20, ge=1, le=50)


class ReplayWebhookDeliveriesTool(EmployeeTool):
    name = "replay_webhook_deliveries"
    description = "Re-send failed or dead-lettered webhook deliveries (one by id, or all recent ones)."
    input_model = ReplayWebhookInput
    risk_level = ToolRisk.LOW_RISK_WRITE
    required_permissions = frozenset({Permission.WEBHOOKS_WRITE})

    async def execute(self, args: ReplayWebhookInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.webhook_service import WebhookService

        if args.delivery_id:
            try:
                targets = [await ctx.uow.webhook_deliveries.get_for_org_or_404(uuid.UUID(args.delivery_id), ctx.org_id)]
            except ValueError as exc:
                raise ValidationAppError("Invalid delivery id") from exc
        else:
            page = await ctx.uow.webhook_deliveries.paginate_for_org(ctx.org_id, limit=200)
            targets = [d for d in page.items if d.status in (WebhookDeliveryStatus.FAILED, WebhookDeliveryStatus.DEAD)][
                : args.max_count
            ]
        service = WebhookService(ctx.uow)
        for delivery in targets:
            await service.replay_delivery(delivery)
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Re-queued {len(targets)} webhook deliver(ies)",
            data={"replayed": len(targets)},
        )


# ============================================================================ high-risk / critical


class ResumeBulkJobTool(EmployeeTool):
    name = "resume_bulk_job"
    description = "Resume a paused bulk job - this sends WhatsApp messages to the remaining recipients."
    input_model = BulkJobInput
    risk_level = ToolRisk.HIGH_RISK_WRITE
    required_permissions = frozenset({Permission.BULK_WRITE})

    async def preview(self, args: BulkJobInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        job = await _resolve_job(ctx, args.job)
        remaining = max(job.total - job.processed, 0)
        if job.status != BulkJobStatus.PAUSED:
            raise AppError(f"'{job.name}' is {job.status}, not paused", code="bulk_not_paused")
        return ApprovalPreview(
            summary=(
                f"Resume bulk job *{job.name}*: {remaining} message(s) will be sent at about {job.rate_per_min}/min."
            ),
            impact={"job_id": str(job.id), "remaining": remaining},
        )

    async def execute(self, args: BulkJobInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.bulk_service import BulkService

        job = await BulkService(ctx.uow).resume(await _resolve_job(ctx, args.job))
        return ToolResult(
            ok=True, untrusted=False, summary=f"Resumed bulk job '{job.name}'", data={"status": job.status}
        )


class CancelBulkJobTool(EmployeeTool):
    name = "cancel_bulk_job"
    description = "Cancel a bulk job permanently; unsent recipients are skipped (cannot be resumed)."
    input_model = BulkJobInput
    risk_level = ToolRisk.HIGH_RISK_WRITE
    required_permissions = frozenset({Permission.BULK_WRITE})

    async def preview(self, args: BulkJobInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        job = await _resolve_job(ctx, args.job)
        remaining = max(job.total - job.processed, 0)
        return ApprovalPreview(
            summary=f"Cancel bulk job *{job.name}* ({job.status}): {remaining} unsent recipient(s) "
            "will be skipped permanently.",
            impact={"job_id": str(job.id), "remaining": remaining},
        )

    async def execute(self, args: BulkJobInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.bulk_service import BulkService

        job = await BulkService(ctx.uow).cancel(await _resolve_job(ctx, args.job))
        return ToolResult(
            ok=True, untrusted=False, summary=f"Canceled bulk job '{job.name}'", data={"status": job.status}
        )


class SendCustomerMessageInput(BaseModel):
    contact: str | None = Field(
        None,
        max_length=120,
        description="Recipient's name as it appears in the chats (preferred). The system looks up their number.",
    )
    to: str | None = Field(
        None,
        min_length=6,
        max_length=64,
        description="Recipient phone in international format - ONLY if the user typed it or a tool returned it. "
        "Never guess or recall a number.",
    )
    text: str = Field(..., min_length=1, max_length=2000)
    device: str | None = Field(None, max_length=120, description="Sending device name/id (optional if only one)")
    recipient_name: str | None = Field(None, description="Set by the system after lookup; leave empty")
    known_contact: bool | None = Field(None, description="Set by the system after lookup; leave empty")


def _phone_of(jid: str) -> str | None:
    local, _, server = jid.partition("@")
    return local.split(":")[0] if server in ("s.whatsapp.net", "c.us") and local.split(":")[0].isdigit() else None


class SendCustomerMessageTool(EmployeeTool):
    name = "send_customer_message"
    description = (
        "Send a WhatsApp text from one of the organization's devices to a person. Pass `contact` (their name from "
        "the chats) - the number is looked up from real chats - or `to` only when the user gave the number. The user "
        "then sees the recipient and exact text and must press Send; don't ask for confirmation yourself."
    )
    input_model = SendCustomerMessageInput
    risk_level = ToolRisk.HIGH_RISK_WRITE
    required_permissions = frozenset({Permission.MESSAGES_SEND})

    async def resolve(self, args: SendCustomerMessageInput, ctx: ToolContext) -> SendCustomerMessageInput:  # type: ignore[override]
        given = "".join(ch for ch in (args.to or "") if ch.isdigit()) or None
        if args.contact:
            private, participants, names = await _find_person(ctx, args.contact)
            numbers: dict[str, str] = {}
            for jid in [*private, *participants]:
                phone = _phone_of(jid)
                if phone:
                    numbers.setdefault(phone, names.get(jid) or args.contact)
            if given:
                if numbers and given not in numbers and not any(given.endswith(n[-10:]) for n in numbers):
                    known = ", ".join(f"{n} (+{p})" for p, n in list(numbers.items())[:5])
                    raise ValidationAppError(
                        f"+{given} is not the number of '{args.contact}' in the chats ({known}). "
                        "Ask the user which number is right."
                    )
            elif not numbers and (private or participants):
                raise ValidationAppError(
                    f"'{args.contact}' is in the contacts, but WhatsApp hides their phone number from linked devices "
                    "(privacy ID only), so it can't be messaged by number. Ask the user for the number."
                )
            elif not numbers:
                raise NotFoundError(
                    f"No WhatsApp chat or saved contact named '{args.contact}' was found, so their number is unknown. "
                    "Ask the user for the number (never guess one), then save_contact it so the name works next time."
                )
            elif len(numbers) > 1:
                options = "; ".join(f"{n} (+{p})" for p, n in list(numbers.items())[:6])
                raise ValidationAppError(f"Several contacts match '{args.contact}': {options}. Ask the user which one.")
            else:
                given = next(iter(numbers))
            name = numbers.get(given) or next((n for p, n in numbers.items() if given.endswith(p[-10:])), None)
            return args.model_copy(update={"to": given, "recipient_name": name, "known_contact": name is not None})
        if not given:
            raise ValidationAppError(
                "Who should receive it? Give `contact` (a name from the chats) or `to` (a number)."
            )
        _, _, names = await _find_person(ctx, given)
        name = next(iter(names.values()), None)
        return args.model_copy(update={"to": given, "recipient_name": name, "known_contact": bool(names)})

    async def preview(self, args: SendCustomerMessageInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        device = await _resolve_device(ctx, args.device, connected=True)
        snippet = args.text if len(args.text) <= 300 else args.text[:297] + "..."
        who = f"{args.recipient_name} (+{args.to})" if args.recipient_name else f"+{args.to} (not in your chats)"
        return ApprovalPreview(
            summary=f'Send from *{device.name}* to *{who}*:\n"{snippet}"',
            impact={"device_id": str(device.id), "recipient": args.to, "recipient_name": args.recipient_name},
        )

    async def execute(self, args: SendCustomerMessageInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.schemas.message import SendMessageRequest
        from app.services.message_service import MessageService

        if not args.to:
            return ToolResult(ok=False, error="No recipient number.")
        device = await _resolve_device(ctx, args.device, connected=True)
        ref = f"employee:{ctx.extras.get('approval_id') or ctx.run_id}"
        accepted = await MessageService(ctx.uow).send_text(
            ctx.org_id, SendMessageRequest(device_id=device.id, to=args.to, text=args.text), client_ref=ref
        )
        who = f"{args.recipient_name} (+{args.to})" if args.recipient_name else f"+{args.to}"
        return ToolResult(
            ok=True,
            untrusted=False,
            summary=f"Sent message to {who} from '{device.name}'",
            data={"message_id": str(accepted.message_id), "status": str(accepted.status)},
        )


class DecideApprovalInput(BaseModel):
    approval_id: str = Field(..., description="Id from customer_agent_overview")
    decision: Literal["approve", "reject"]


class DecideCustomerAgentApprovalTool(EmployeeTool):
    name = "decide_customer_agent_approval"
    description = "Approve or reject an action the customer-facing AI agent is waiting on."
    input_model = DecideApprovalInput
    risk_level = ToolRisk.HIGH_RISK_WRITE
    required_permissions = frozenset({Permission.AGENT_APPROVE})

    async def _approval(self, args: DecideApprovalInput, ctx: ToolContext) -> Any:
        try:
            approval = await ctx.uow.agent_approvals.get_for_org(uuid.UUID(args.approval_id), ctx.org_id)
        except ValueError as exc:
            raise ValidationAppError("Invalid approval id") from exc
        if approval is None or approval.actor_user_id is not None or approval.status != ApprovalStatus.PENDING:
            raise NotFoundError("No pending customer-agent approval with that id")
        return approval

    async def preview(self, args: DecideApprovalInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        approval = await self._approval(args, ctx)
        return ApprovalPreview(
            summary=f"*{args.decision.title()}* the customer agent's request: {approval.summary}",
            impact={"approval_id": str(approval.id), "tool": approval.tool_name},
        )

    async def execute(self, args: DecideApprovalInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.agent.approvals import ApprovalService, requester_notice
        from app.services.agent.inbound import AgentInboundService

        approval = await self._approval(args, ctx)
        service, actor = ApprovalService(ctx.uow), f"user:{ctx.actor_user_id}:ai-employee"
        decision = await (
            service.approve(approval, actor=actor)
            if args.decision == "approve"
            else service.reject(approval, actor=actor)
        )
        await ctx.uow.commit()
        if decision.executed or (args.decision == "reject" and decision.ok):
            await AgentInboundService(ctx.uow).notify_requester(approval, requester_notice(decision))
        return ToolResult(
            ok=decision.ok,
            untrusted=False,
            summary=decision.message,
            error=None if decision.ok else decision.message,
            data={"status": approval.status},
        )


class LogoutDeviceTool(EmployeeTool):
    name = "logout_device"
    description = "Log a device out of WhatsApp, ending its session (it must be re-linked by scanning a QR code)."
    input_model = DeviceInput
    risk_level = ToolRisk.CRITICAL
    required_permissions = frozenset({Permission.DEVICES_WRITE})

    async def preview(self, args: DeviceInput, ctx: ToolContext) -> ApprovalPreview:  # type: ignore[override]
        device = await _resolve_device(ctx, args.device)
        return ApprovalPreview(
            summary=(
                f"Log out device *{device.name}* (+{device.phone_number or '?'}). It will stop "
                "sending and receiving until someone scans a new QR code."
            ),
            impact={"device_id": str(device.id), "status": device.status},
        )

    async def execute(self, args: DeviceInput, ctx: ToolContext) -> ToolResult:  # type: ignore[override]
        from app.services.device_service import DeviceService

        device = await _resolve_device(ctx, args.device)
        await DeviceService(ctx.uow).logout(device, actor_user_id=ctx.actor_user_id, via="ai_employee")
        await ctx.uow.commit()
        return ToolResult(
            ok=True, untrusted=False, summary=f"Logged out device '{device.name}'", data={"device": device.name}
        )


PRODUCT_TOOLS: list[Tool] = [
    ListDevicesTool(),
    MessagingOverviewTool(),
    UsageSummaryTool(),
    SearchMessagesTool(),
    ChatActivityTool(),
    ListGroupsTool(),
    SaveContactTool(),
    ListBulkJobsTool(),
    WebhookHealthTool(),
    SearchAuditLogTool(),
    BillingStatusTool(),
    ListTeamTool(),
    CustomerAgentOverviewTool(),
    ReconnectDeviceTool(),
    PauseBulkJobTool(),
    ReplayWebhookDeliveriesTool(),
    ResumeBulkJobTool(),
    CancelBulkJobTool(),
    SendCustomerMessageTool(),
    DecideCustomerAgentApprovalTool(),
    LogoutDeviceTool(),
]
