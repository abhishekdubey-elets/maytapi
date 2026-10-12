"""AI employee pipeline. Channels: Meta WhatsApp Cloud API ("whatsapp") or a QR-linked device ("wa_device").

    webhook (fast):  signature -> parse -> dedupe (Redis + UNIQUE) -> persist event -> enqueue -> 200
    worker:          identity (or LINK code) -> settings/enabled -> rate limit -> conversation -> transcript
                     -> read + typing -> approvals | commands | EmployeeAgent -> reply (text or buttons)

Idempotent: a redelivered or retried event never re-runs the agent; a stored-but-undelivered reply is re-sent.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.channels import bridge_device
from app.channels.base import AgentMessage, Button, ChannelSendError, DeliveryUpdate, InboundMessage
from app.channels.whatsapp_cloud.adapter import get_whatsapp_cloud
from app.core.config import settings
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import AgentConversationStatus, EmployeeEventStatus
from app.infra.redis import get_redis, rate_limit
from app.models.agent import AgentApproval
from app.models.employee import EmployeeConversation, EmployeeInboundEvent, EmployeeMessage, EmployeeSettings
from app.services.agent import jobs
from app.services.agent.util import mask_jid
from app.services.employee.identity import EmployeePrincipal, IdentityService, parse_link_command

logger = get_logger("employee.inbound")

_DELIVERY_RANK = {"received": 0, "pending": 0, "sent": 1, "delivered": 2, "read": 3, "failed": 4}
_APPROVE_TEXT = re.compile(r"^\s*/?(approve|reject)\s+([A-Za-z0-9]{6})\s*$", re.I)

HELP_TEXT = (
    "*I'm your OpenMaytapi AI employee.* Ask in plain words, for example:\n"
    '- "How are my devices doing?"\n'
    '- "How many messages did we send today?"\n'
    '- "Any failed webhooks?"\n'
    '- "What\'s our refund policy?" (from your knowledge base)\n\n'
    "I act with *your* permissions and ask before anything risky.\n"
    "/whoami - account and organization\n/reset - start a fresh conversation\n/unlink - disconnect this number"
)


# ============================================================================ webhook side (fast path)


async def accept_inbound(uow: UnitOfWork, messages: list[InboundMessage]) -> tuple[int, int]:
    """Persist + enqueue. No LLM and no outbound HTTP here - Meta must get its 200 quickly."""
    accepted, duplicates = 0, 0
    queued: list[str] = []
    redis = get_redis()
    for msg in messages:
        try:
            fresh = bool(
                await redis.set(f"dedupe:employee:{msg.channel}:{msg.external_message_id}", "1", nx=True, ex=86_400)
            )
        except Exception:  # Redis down: the UNIQUE constraint still protects us
            fresh = True
        if not fresh:
            duplicates += 1
            continue
        event = EmployeeInboundEvent(
            channel=msg.channel,
            external_id=msg.external_message_id,
            sender_external_id=msg.sender_external_id,
            payload=msg.model_dump(mode="json"),
        )
        try:
            async with uow.session.begin_nested():
                uow.employee_events.add(event)
        except IntegrityError:
            duplicates += 1
            continue
        queued.append(str(event.id))
        accepted += 1
    await uow.commit()  # durable before any worker can see the job
    for event_id in queued:
        jobs.enqueue("employee.handle_inbound", event_id=event_id)
    return accepted, duplicates


async def apply_deliveries(uow: UnitOfWork, updates: list[DeliveryUpdate]) -> int:
    changed = 0
    for upd in updates:
        row = await uow.employee_messages.get_by_external(upd.channel, upd.external_message_id)
        if row is not None and _DELIVERY_RANK.get(upd.status, 0) > _DELIVERY_RANK.get(row.delivery_status, 0):
            row.delivery_status = upd.status
            row.delivery_error = (upd.error or "")[:500] or None
            changed += 1
    await uow.commit()
    return changed


# ============================================================================ worker side


class EmployeeInboundService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow
        self.adapter = get_whatsapp_cloud()
        self.identity = IdentityService(uow)

    async def handle(self, event_id: uuid.UUID) -> str:
        event = await self.uow.employee_events.get(event_id)
        if event is None:
            return "missing"
        if event.status in (EmployeeEventStatus.PROCESSED, EmployeeEventStatus.IGNORED):
            return "already_done"
        event.status = EmployeeEventStatus.PROCESSING
        event.attempts += 1
        inbound = InboundMessage.model_validate(event.payload)
        outcome = await self._process(inbound)
        event.status = EmployeeEventStatus.IGNORED if outcome.startswith("ignored") else EmployeeEventStatus.PROCESSED
        event.processed_at = datetime.now(UTC)
        await self.uow.commit()
        logger.info("employee_event_done", outcome=outcome, sender=mask_jid(inbound.sender_external_id))
        return outcome

    async def _process(self, inbound: InboundMessage) -> str:
        resolution = await self.identity.resolve(inbound.channel, inbound.sender_external_id)
        link_code = parse_link_command(inbound.text) if not inbound.button_id else None
        if link_code:
            ok, reply = await self.identity.redeem(
                inbound.channel,
                inbound.sender_external_id,
                link_code,
                inbound.sender_name,
                sender_phone=inbound.sender_phone,
                required_org_id=await self._device_org(inbound),
            )
            await self.uow.commit()
            await self._send_direct(inbound, reply)
            return "linked" if ok else "ignored:link_failed"
        principal = resolution.principal
        if principal is None:
            if await self._cooldown(f"unlinked:{inbound.sender_external_id}"):
                await self._send_direct(inbound, resolution.message)
            return f"ignored:{resolution.problem}"

        org_settings = await self.uow.employee_settings.get_by_org(principal.org_id)
        if org_settings is None or not org_settings.enabled:
            if await self._cooldown(f"disabled:{inbound.sender_external_id}"):
                await self._send_direct(
                    inbound,
                    (
                        f"The AI employee is turned off for *{principal.organization.name}*. "
                        "An admin can enable it in OpenMaytapi → AI Employee."
                    ),
                )
            return "ignored:disabled"
        try:
            allowed, _, _ = await rate_limit(f"employee:user:{principal.user.id}", settings.employee_rate_limit_per_min)
        except Exception:
            allowed = True
        if not allowed:
            if await self._cooldown(f"ratelimited:{principal.user.id}"):
                await self._send_direct(inbound, "You're sending messages quickly — give me a minute.")
            return "ignored:rate_limited"

        conversation = await self._conversation(principal, inbound.channel)
        user_msg = await self.uow.employee_messages.get_by_external(inbound.channel, inbound.external_message_id)
        if user_msg is None:
            user_msg = await self._store(
                conversation,
                principal,
                role="user",
                content=inbound.text,
                external_message_id=inbound.external_message_id,
                attachments=[a.model_dump(mode="json") for a in inbound.attachments],
                meta={"button_id": inbound.button_id} if inbound.button_id else {},
            )
        else:  # retried job: deliver whatever was produced last time instead of re-running anything
            pending = [
                m
                for m in await self.uow.employee_messages.list_for_conversation(conversation.id)
                if m.role == "assistant" and m.meta.get("reply_to") == inbound.external_message_id
            ]
            if pending:
                for reply in pending:
                    if reply.delivery_status == "pending":
                        await self._deliver(reply, principal)
                return "replayed"
        await self.uow.commit()
        await self._mark_read(inbound)

        if not inbound.is_supported:
            await self._reply(
                conversation,
                principal,
                inbound,
                f"I can't read {inbound.unsupported_reason} yet — please send text, an image or a document.",
            )
            return "unsupported"
        decided = await self._maybe_decide_approval(inbound, principal, conversation)
        if decided:
            return decided
        command = await self._maybe_command(inbound, principal, conversation)
        if command:
            return command

        from app.services.employee.agent import SEND_TOOLS, EmployeeAgent

        agent_message = AgentMessage(
            id=user_msg.id,
            user_id=principal.user.id,
            organization_id=principal.org_id,
            conversation_id=conversation.id,
            channel=inbound.channel,
            external_message_id=inbound.external_message_id,
            content=inbound.text,
            attachments=inbound.attachments,
            timestamp=inbound.timestamp,
        )
        turn = await EmployeeAgent(self.uow).run(agent_message, principal, conversation, org_settings)
        buttons = None
        if turn.approval is not None:
            sending = turn.approval.tool_name in SEND_TOOLS
            buttons = [
                Button(id=f"approve:{turn.approval.id}", title="✅ Send" if sending else "Approve"),
                Button(id=f"reject:{turn.approval.id}", title="❌ Don't send" if sending else "Reject"),
            ]
        await self._reply(conversation, principal, inbound, turn.text, run_id=turn.run.id, buttons=buttons)
        if conversation.message_count >= settings.agent_summary_trigger_messages:
            jobs.enqueue("employee.summarize_conversation", conversation_id=str(conversation.id))
        return str(turn.status)

    # ------------------------------------------------------------------ approvals & commands (deterministic)
    async def _maybe_decide_approval(
        self, inbound: InboundMessage, principal: EmployeePrincipal, conversation: EmployeeConversation
    ) -> str | None:
        from app.services.agent.approvals import ApprovalService

        decision, approval = None, None
        if inbound.button_id and inbound.button_id.split(":", 1)[0] in ("approve", "reject"):
            decision, raw_id = inbound.button_id.split(":", 1)
            try:
                approval = await self.uow.agent_approvals.get_for_org(uuid.UUID(raw_id), principal.org_id)
            except ValueError:
                approval = None
        elif m := _APPROVE_TEXT.match(inbound.text or ""):
            decision = m.group(1).lower()
            approval = next((a for a in await self._pending(principal) if a.code == m.group(2).upper()), None)
        if decision is None:
            return None
        # Only the user who requested the action can decide it from WhatsApp.
        if approval is None or approval.actor_user_id != principal.user.id:
            await self._reply(conversation, principal, inbound, "I couldn't find that pending request for you.")
            return "approval:not_found"
        service = ApprovalService(self.uow)
        actor = f"user:{principal.user.id}:whatsapp"
        result = await (
            service.approve(approval, actor=actor) if decision == "approve" else service.reject(approval, actor=actor)
        )
        await self.uow.commit()
        await self._reply(conversation, principal, inbound, result.message)
        return f"approval:{decision}"

    async def _pending(self, principal: EmployeePrincipal) -> list[AgentApproval]:
        from app.services.agent.approvals import ApprovalService

        await ApprovalService(self.uow).expire_stale(principal.org_id)
        return await self.uow.agent_approvals.pending_for_actor(principal.org_id, principal.user.id)

    async def _maybe_command(
        self, inbound: InboundMessage, principal: EmployeePrincipal, conversation: EmployeeConversation
    ) -> str | None:
        text = (inbound.text or "").strip().lower()
        if not text.startswith("/"):
            return None
        cmd = text[1:].split()[0] if len(text) > 1 else ""
        if cmd in ("help", "start"):
            reply = HELP_TEXT
        elif cmd == "whoami":
            role = sorted(principal.permissions)
            reply = (
                f"You're *{principal.user.full_name or principal.user.email}* in *{principal.organization.name}* "
                f"with {len(role)} permission(s)."
            )
        elif cmd in ("reset", "new"):
            self._close(conversation)
            jobs.enqueue("employee.summarize_conversation", conversation_id=str(conversation.id), final=True)
            reply = "🧹 Fresh start. What do you need?"
        elif cmd == "unlink":
            await self.identity.revoke(principal.identity, actor_user_id=principal.user.id)
            reply = (
                "This number is disconnected from your OpenMaytapi account. Link it again any time from the dashboard."
            )
        elif cmd == "cancel":
            pending = await self._pending(principal)
            from app.domain.enums import ApprovalStatus
            from app.services.agent.approvals import ApprovalService

            for approval in pending:
                await ApprovalService(self.uow).reject(
                    approval, actor=f"user:{principal.user.id}:whatsapp", status=ApprovalStatus.CANCELLED
                )
            reply = f"Cancelled {len(pending)} pending request(s)." if pending else "Nothing pending to cancel."
        else:
            return None
        await self.uow.commit()
        await self._reply(conversation, principal, inbound, reply)
        return f"command:{cmd}"

    # ------------------------------------------------------------------ persistence & delivery
    async def _conversation(self, principal: EmployeePrincipal, channel: str) -> EmployeeConversation:
        now = datetime.now(UTC)
        conv = await self.uow.employee_conversations.active_for_user(principal.org_id, principal.user.id, channel)
        idle = timedelta(hours=settings.agent_conversation_inactivity_hours)
        if conv is not None and conv.last_message_at is not None and now - conv.last_message_at > idle:
            self._close(conv)
            jobs.enqueue("employee.summarize_conversation", conversation_id=str(conv.id), final=True)
            conv = None
        if conv is None:
            conv = EmployeeConversation(
                organization_id=principal.org_id,
                user_id=principal.user.id,
                identity_id=principal.identity.id,
                channel=channel,
            )
            self.uow.employee_conversations.add(conv)
            await self.uow.flush()
        return conv

    @staticmethod
    def _close(conversation: EmployeeConversation) -> None:
        conversation.status = AgentConversationStatus.ARCHIVED
        conversation.closed_at = datetime.now(UTC)

    async def _store(
        self,
        conversation: EmployeeConversation,
        principal: EmployeePrincipal,
        *,
        role: str,
        content: str,
        **fields: object,
    ) -> EmployeeMessage:
        row = EmployeeMessage(
            organization_id=principal.org_id,
            conversation_id=conversation.id,
            user_id=principal.user.id,
            channel=conversation.channel,
            role=role,
            content=content,
            **fields,
        )
        self.uow.employee_messages.add(row)
        conversation.message_count += 1
        conversation.last_message_at = datetime.now(UTC)
        if role == "user" and not conversation.title and content.strip():
            conversation.title = content.strip().splitlines()[0][:60]
        await self.uow.flush()
        return row

    async def _reply(
        self,
        conversation: EmployeeConversation,
        principal: EmployeePrincipal,
        inbound: InboundMessage,
        text: str,
        *,
        run_id: uuid.UUID | None = None,
        buttons: list[Button] | None = None,
    ) -> None:
        meta: dict[str, object] = {"reply_to": inbound.external_message_id}
        if buttons:
            meta["buttons"] = [b.model_dump() for b in buttons]
        row = await self._store(
            conversation,
            principal,
            role="assistant",
            content=text,
            delivery_status="pending",
            agent_run_id=run_id,
            meta=meta,
        )
        await self.uow.commit()  # persisted before sending, so a crash can't lose or duplicate the reply
        await self._deliver(row, principal)

    async def _deliver(self, row: EmployeeMessage, principal: EmployeePrincipal) -> None:
        buttons = [Button(**b) for b in row.meta.get("buttons", [])]
        try:
            ids = await self._send(
                principal.identity.channel,
                principal.identity.external_id,
                row.content,
                buttons,
                client_ref=f"employee-reply:{row.id}",
            )
        except ChannelSendError as exc:
            if exc.retryable:
                raise  # Celery retries the job; the replay path re-sends this stored reply
            row.delivery_status, row.delivery_error = "failed", str(exc)[:500]
            await self.uow.commit()
            return
        row.delivery_status = "sent"
        row.external_message_id = ids[-1] if ids else None
        await self.uow.commit()

    async def _send(
        self,
        channel: str,
        external_id: str,
        text: str,
        buttons: list[Button] | None = None,
        *,
        client_ref: str | None = None,
    ) -> list[str]:
        """Route an outbound message to the channel the identity belongs to."""
        if channel == bridge_device.CHANNEL:
            device_id, jid = bridge_device.split_external_id(external_id)
            sender = bridge_device.BridgeDeviceSender(self.uow, device_id)
            return await (
                sender.send_buttons(jid, text, buttons, client_ref=client_ref)
                if buttons
                else sender.send_text(jid, text, client_ref=client_ref)
            )
        return await (
            self.adapter.send_buttons(external_id, text, buttons)
            if buttons
            else self.adapter.send_text(external_id, text)
        )

    async def _mark_read(self, inbound: InboundMessage) -> None:
        if inbound.channel == bridge_device.CHANNEL:
            device_id, _ = bridge_device.split_external_id(inbound.sender_external_id)
            await bridge_device.BridgeDeviceSender(self.uow, device_id).mark_read(inbound)
        else:
            await self.adapter.mark_as_read(inbound.external_message_id, typing=True)

    async def _device_org(self, inbound: InboundMessage) -> uuid.UUID | None:
        if inbound.channel != bridge_device.CHANNEL:
            return None
        device = await self.uow.devices.get(bridge_device.split_external_id(inbound.sender_external_id)[0])
        return device.organization_id if device else uuid.UUID(int=0)

    async def _send_direct(self, inbound: InboundMessage, text: str) -> None:
        """For senders without a resolved account (no conversation to attach the message to)."""
        try:
            await self._send(inbound.channel, inbound.sender_external_id, text)
        except ChannelSendError as exc:
            logger.warning("employee_direct_send_failed", code=exc.code, retryable=exc.retryable)

    async def _cooldown(self, key: str) -> bool:
        try:
            return bool(
                await get_redis().set(
                    f"employee:notice:{key}", "1", nx=True, ex=settings.employee_unlinked_reply_cooldown_minutes * 60
                )
            )
        except Exception:
            return True


async def get_or_create_settings(uow: UnitOfWork, org_id: uuid.UUID) -> EmployeeSettings:
    row = await uow.employee_settings.get_by_org(org_id)
    if row is None:
        row = EmployeeSettings(organization_id=org_id)
        uow.employee_settings.add(row)
        await uow.flush()
    return row
