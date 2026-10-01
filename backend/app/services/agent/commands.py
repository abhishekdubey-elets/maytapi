"""Deterministic chat commands, handled before the LLM ever sees the message.

Everyone:   /help, /reset, /memory, /memory clear
Operators:  APPROVE <code> (or /approve <code>), /cancel [code]
A customer typing "APPROVE ..." is just chatting - approvals never flow through the model or from customers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.db.uow import UnitOfWork
from app.domain.enums import ApprovalStatus, ContactRole
from app.models.agent import AgentApproval, AgentContact, AgentConversation
from app.services.agent.approvals import ApprovalDecision, ApprovalService
from app.services.agent.memory import MemoryService

_APPROVE = re.compile(r"^\s*/?approve\s+([A-Za-z0-9]{6})\s*$", re.I)
_CANCEL = re.compile(r"^\s*/(?:cancel|reject)(?:\s+([A-Za-z0-9]{6}))?\s*$", re.I)

HELP_TEXT = (
    "*How I can help*\n"
    "Ask me anything about our products and services - I'll answer right away, and bring in a team member "
    "whenever you need one.\n\n"
    "/reset - start a fresh conversation\n"
    "/memory - what I remember about you (/memory clear to erase it)"
)


@dataclass
class CommandOutcome:
    text: str
    reset: bool = False
    decision: ApprovalDecision | None = None  # set when an operator decided an approval


def looks_like_command(text: str) -> bool:
    t = text.strip()
    return t.startswith("/") or bool(_APPROVE.match(t))


class CommandHandler:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow
        self.approvals = ApprovalService(uow)

    async def handle(
        self, text: str, *, contact: AgentContact, role: ContactRole, conversation: AgentConversation
    ) -> CommandOutcome | None:
        raw = text.strip()
        if role is ContactRole.OPERATOR:
            if m := _APPROVE.match(raw):
                return await self._approve(contact, m.group(1).upper())
            if m := _CANCEL.match(raw):
                return await self._cancel(contact, m.group(1))
        if not raw.startswith("/"):
            return None
        cmd, _, arg = raw[1:].partition(" ")
        cmd, arg = cmd.lower(), arg.strip().lower()
        if cmd in {"help", "start"}:
            return CommandOutcome(HELP_TEXT)
        if cmd in {"reset", "new"}:
            return CommandOutcome("🧹 Fresh start! How can I help you?", reset=True)
        if cmd == "memory":
            memory = MemoryService(self.uow)
            if arg in {"clear", "forget", "delete"}:
                count = await memory.clear(contact.id)
                self.uow.audit.record(
                    action="agent.memory.cleared",
                    organization_id=contact.organization_id,
                    target_type="agent_contact",
                    target_id=str(contact.id),
                    metadata={"count": count},
                )
                return CommandOutcome(f"Done - I've forgotten {count} note(s) about you.")
            items = await self.uow.agent_memories.list_for_contact(contact.id, limit=10)
            if not items:
                return CommandOutcome("I haven't saved anything about you yet.")
            return CommandOutcome(
                "*What I remember*\n"
                + "\n".join(f"- {m.content[:150]}" for m in items)
                + "\n\nSend /memory clear to erase it."
            )
        return None  # unknown slash text: let the agent answer naturally

    async def _pending(self, contact: AgentContact) -> list[AgentApproval]:
        await self.approvals.expire_stale(contact.organization_id)
        return await self.uow.agent_approvals.pending_for_device(contact.device_id)

    async def _approve(self, contact: AgentContact, code: str) -> CommandOutcome:
        pending = await self._pending(contact)
        approval = next((a for a in pending if a.code == code), None)
        if approval is None:
            codes = ", ".join(a.code for a in pending[:5]) or "none"
            return CommandOutcome(f"No pending request with code {code}. Pending: {codes}")
        decision = await self.approvals.approve(approval, actor=f"operator:{contact.jid}")
        return CommandOutcome(decision.message, decision=decision)

    async def _cancel(self, contact: AgentContact, code: str | None) -> CommandOutcome:
        pending = await self._pending(contact)
        targets = [a for a in pending if (code and a.code == code.upper()) or (not code and a.contact_id == contact.id)]
        if not targets:
            return CommandOutcome("There's nothing pending to cancel.")
        decision = None
        for approval in targets:
            decision = await self.approvals.reject(
                approval, actor=f"operator:{contact.jid}", status=ApprovalStatus.CANCELLED
            )
        return CommandOutcome(f"Cancelled {len(targets)} pending request(s). Nothing was changed.", decision=decision)
