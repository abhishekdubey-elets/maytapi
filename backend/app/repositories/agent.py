"""Repositories for the AI agent bounded context. All reads are tenant-scoped."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update

from app.domain.enums import AgentConversationStatus, ApprovalStatus, MessageDirection
from app.models.agent import (
    AgentApproval,
    AgentConfig,
    AgentContact,
    AgentConversation,
    AgentHttpTool,
    AgentMemory,
    AgentRun,
    AgentStep,
    AgentToolCall,
    KnowledgeChunk,
    KnowledgeDocument,
)
from app.models.message import Message
from app.repositories.base import OrgScopedRepository
from app.repositories.pagination import PageResult, keyset_paginate


class AgentConfigRepository(OrgScopedRepository[AgentConfig]):
    model = AgentConfig

    async def get_default(self, org_id: uuid.UUID) -> AgentConfig | None:
        return await self._one(
            select(AgentConfig).where(AgentConfig.organization_id == org_id, AgentConfig.device_id.is_(None))
        )

    async def get_for_device(self, org_id: uuid.UUID, device_id: uuid.UUID) -> AgentConfig | None:
        return await self._one(
            select(AgentConfig).where(AgentConfig.organization_id == org_id, AgentConfig.device_id == device_id)
        )

    async def resolve(self, org_id: uuid.UUID, device_id: uuid.UUID | None) -> AgentConfig | None:
        """Device override wins; otherwise the org default."""
        if device_id is not None:
            override = await self.get_for_device(org_id, device_id)
            if override is not None:
                return override
        return await self.get_default(org_id)

    async def list_for_org(self, org_id: uuid.UUID) -> list[AgentConfig]:
        stmt = select(AgentConfig).where(AgentConfig.organization_id == org_id).order_by(AgentConfig.created_at)
        return list(await self._all(stmt))


class AgentContactRepository(OrgScopedRepository[AgentContact]):
    model = AgentContact

    async def get_by_jid(self, device_id: uuid.UUID, jid: str) -> AgentContact | None:
        return await self._one(select(AgentContact).where(AgentContact.device_id == device_id, AgentContact.jid == jid))

    async def paginate(
        self, org_id: uuid.UUID, *, device_id: uuid.UUID | None = None, limit: int = 50, cursor: str | None = None
    ) -> PageResult[AgentContact]:
        stmt = select(AgentContact).where(self._org_filter(org_id))
        if device_id is not None:
            stmt = stmt.where(AgentContact.device_id == device_id)
        return await keyset_paginate(self.session, stmt, AgentContact, limit=limit, cursor=cursor)


class AgentConversationRepository(OrgScopedRepository[AgentConversation]):
    model = AgentConversation

    async def active_for_contact(self, contact_id: uuid.UUID) -> AgentConversation | None:
        stmt = (
            select(AgentConversation)
            .where(
                AgentConversation.contact_id == contact_id,
                AgentConversation.status == AgentConversationStatus.ACTIVE,
            )
            .order_by(AgentConversation.created_at.desc())
            .limit(1)
        )
        return await self._one(stmt)

    async def paginate(
        self,
        org_id: uuid.UUID,
        *,
        device_id: uuid.UUID | None = None,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> PageResult[AgentConversation]:
        stmt = select(AgentConversation).where(self._org_filter(org_id))
        if device_id is not None:
            stmt = stmt.where(AgentConversation.device_id == device_id)
        if status:
            stmt = stmt.where(AgentConversation.status == status)
        return await keyset_paginate(self.session, stmt, AgentConversation, limit=limit, cursor=cursor)

    async def list_inactive(self, cutoff: datetime, limit: int = 200) -> list[AgentConversation]:
        stmt = (
            select(AgentConversation)
            .where(
                AgentConversation.status == AgentConversationStatus.ACTIVE,
                AgentConversation.last_message_at < cutoff,
            )
            .limit(limit)
        )
        return list(await self._all(stmt))

    async def transcript(
        self, conversation: AgentConversation, *, after: datetime | None = None, limit: int | None = None
    ) -> list[Message]:
        """Platform messages of this chat that belong to the conversation, oldest first.

        With ``limit`` returns the most recent ``limit`` messages (still oldest first).
        """
        start = after if after is not None and after > conversation.created_at else conversation.created_at
        stmt = select(Message).where(
            Message.organization_id == conversation.organization_id,
            Message.device_id == conversation.device_id,
            Message.chat_jid == conversation.chat_jid,
            Message.created_at > start if after is not None else Message.created_at >= start,
            Message.direction.in_([MessageDirection.INBOUND, MessageDirection.OUTBOUND]),
        )
        if conversation.closed_at is not None:
            stmt = stmt.where(Message.created_at <= conversation.closed_at)
        if limit is not None:
            rows = list(await self._all(stmt.order_by(Message.created_at.desc()).limit(limit)))
            rows.reverse()
            return rows
        return list(await self._all(stmt.order_by(Message.created_at)))


class AgentRunRepository(OrgScopedRepository[AgentRun]):
    model = AgentRun

    async def get_by_trigger(self, message_id: uuid.UUID) -> AgentRun | None:
        return await self._one(select(AgentRun).where(AgentRun.trigger_message_id == message_id))

    async def list_for_conversation(self, conversation_id: uuid.UUID) -> list[AgentRun]:
        stmt = select(AgentRun).where(AgentRun.conversation_id == conversation_id).order_by(AgentRun.started_at)
        return list(await self._all(stmt))

    async def paginate(
        self,
        org_id: uuid.UUID,
        *,
        status: str | None = None,
        device_id: uuid.UUID | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> PageResult[AgentRun]:
        stmt = select(AgentRun).where(self._org_filter(org_id))
        if status:
            stmt = stmt.where(AgentRun.status == status)
        if device_id is not None:
            stmt = stmt.where(AgentRun.device_id == device_id)
        return await keyset_paginate(self.session, stmt, AgentRun, limit=limit, cursor=cursor)


class AgentStepRepository(OrgScopedRepository[AgentStep]):
    model = AgentStep

    async def list_for_runs(self, run_ids: list[uuid.UUID]) -> list[AgentStep]:
        if not run_ids:
            return []
        stmt = select(AgentStep).where(AgentStep.run_id.in_(run_ids)).order_by(AgentStep.step_index)
        return list(await self._all(stmt))


class AgentToolCallRepository(OrgScopedRepository[AgentToolCall]):
    model = AgentToolCall

    async def list_for_runs(self, run_ids: list[uuid.UUID]) -> list[AgentToolCall]:
        if not run_ids:
            return []
        stmt = select(AgentToolCall).where(AgentToolCall.run_id.in_(run_ids)).order_by(AgentToolCall.created_at)
        return list(await self._all(stmt))

    async def paginate(
        self,
        org_id: uuid.UUID,
        *,
        tool_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> PageResult[AgentToolCall]:
        stmt = select(AgentToolCall).where(self._org_filter(org_id))
        if tool_name:
            stmt = stmt.where(AgentToolCall.tool_name == tool_name)
        if status:
            stmt = stmt.where(AgentToolCall.status == status)
        return await keyset_paginate(self.session, stmt, AgentToolCall, limit=limit, cursor=cursor)


class AgentApprovalRepository(OrgScopedRepository[AgentApproval]):
    model = AgentApproval

    async def pending_for_contact(self, contact_id: uuid.UUID) -> list[AgentApproval]:
        stmt = (
            select(AgentApproval)
            .where(AgentApproval.contact_id == contact_id, AgentApproval.status == ApprovalStatus.PENDING)
            .order_by(AgentApproval.created_at.desc())
        )
        return list(await self._all(stmt))

    async def pending_for_device(self, device_id: uuid.UUID) -> list[AgentApproval]:
        stmt = (
            select(AgentApproval)
            .where(AgentApproval.device_id == device_id, AgentApproval.status == ApprovalStatus.PENDING)
            .order_by(AgentApproval.created_at.desc())
        )
        return list(await self._all(stmt))

    async def pending_for_actor(self, org_id: uuid.UUID, user_id: uuid.UUID) -> list[AgentApproval]:
        """Pending AI-employee approvals requested by (and decidable by) one platform user."""
        stmt = (
            select(AgentApproval)
            .where(
                AgentApproval.organization_id == org_id,
                AgentApproval.actor_user_id == user_id,
                AgentApproval.status == ApprovalStatus.PENDING,
            )
            .order_by(AgentApproval.created_at.desc())
        )
        return list(await self._all(stmt))

    async def expire_stale(self, now: datetime, org_id: uuid.UUID | None = None) -> int:
        stmt = (
            update(AgentApproval)
            .where(AgentApproval.status == ApprovalStatus.PENDING, AgentApproval.expires_at < now)
            .values(status=ApprovalStatus.EXPIRED, decided_at=now, decided_by="system")
            .execution_options(synchronize_session="fetch")
        )
        if org_id is not None:
            stmt = stmt.where(AgentApproval.organization_id == org_id)
        result = await self.session.execute(stmt)
        return result.rowcount or 0  # type: ignore[attr-defined]

    async def transition(self, approval_id: uuid.UUID, *, to: ApprovalStatus, actor: str, now: datetime) -> bool:
        """Atomic compare-and-set from PENDING; returns False if someone else decided first."""
        result = await self.session.execute(
            update(AgentApproval)
            .where(AgentApproval.id == approval_id, AgentApproval.status == ApprovalStatus.PENDING)
            .values(status=to, decided_at=now, decided_by=actor)
            .execution_options(synchronize_session=False)
        )
        return (result.rowcount or 0) == 1  # type: ignore[attr-defined]

    async def paginate(
        self, org_id: uuid.UUID, *, status: str | None = None, limit: int = 50, cursor: str | None = None
    ) -> PageResult[AgentApproval]:
        stmt = select(AgentApproval).where(self._org_filter(org_id))
        if status:
            stmt = stmt.where(AgentApproval.status == status)
        return await keyset_paginate(self.session, stmt, AgentApproval, limit=limit, cursor=cursor)


class AgentMemoryRepository(OrgScopedRepository[AgentMemory]):
    model = AgentMemory

    async def list_for_contact(self, contact_id: uuid.UUID, limit: int = 20) -> list[AgentMemory]:
        stmt = (
            select(AgentMemory)
            .where(AgentMemory.contact_id == contact_id)
            .order_by(AgentMemory.created_at.desc())
            .limit(limit)
        )
        return list(await self._all(stmt))

    async def nearest(
        self, contact_id: uuid.UUID, vector: list[float], *, limit: int
    ) -> list[tuple[AgentMemory, float]]:
        """Top-``limit`` memories of a contact by cosine similarity (1 - cosine distance)."""
        distance = AgentMemory.embedding.cosine_distance(vector)
        stmt = (
            select(AgentMemory, distance.label("d"))
            .where(AgentMemory.contact_id == contact_id, AgentMemory.embedding.is_not(None))
            .order_by(distance)
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        return [(m, 1.0 - float(d)) for m, d in rows]


class KnowledgeDocumentRepository(OrgScopedRepository[KnowledgeDocument]):
    model = KnowledgeDocument

    async def paginate(self, org_id: uuid.UUID, *, limit: int = 50, cursor: str | None = None):  # type: ignore[no-untyped-def]
        stmt = select(KnowledgeDocument).where(self._org_filter(org_id))
        return await keyset_paginate(self.session, stmt, KnowledgeDocument, limit=limit, cursor=cursor)

    async def find_by_title(self, org_id: uuid.UUID, text: str, limit: int = 5) -> list[KnowledgeDocument]:
        """Forgiving title lookup: case, file extensions, punctuation and extra words don't matter; the file name
        counts too. Best match first."""
        stmt = (
            select(KnowledgeDocument)
            .where(self._org_filter(org_id), KnowledgeDocument.status == "ready")
            .order_by(KnowledgeDocument.created_at.desc())
            .limit(500)
        )
        wanted = _norm_title(text)
        wanted_tokens = set(wanted.split())
        scored: list[tuple[float, KnowledgeDocument]] = []
        for doc in await self._all(stmt):
            best = 0.0
            for candidate in (doc.title, doc.filename or ""):
                have = _norm_title(candidate)
                if not have or not wanted:
                    continue
                if wanted == have:
                    score = 3.0
                elif wanted in have or have in wanted:
                    score = 2.0
                else:
                    tokens = set(have.split())
                    score = len(wanted_tokens & tokens) / max(len(wanted_tokens), 1)
                best = max(best, score)
            if best >= 0.5:
                scored.append((best, doc))
        scored.sort(key=lambda pair: -pair[0])
        return [doc for _, doc in scored[:limit]]

    async def list_titles(self, org_id: uuid.UUID, limit: int = 30) -> list[str]:
        stmt = (
            select(KnowledgeDocument.title)
            .where(self._org_filter(org_id), KnowledgeDocument.status == "ready")
            .order_by(KnowledgeDocument.created_at.desc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars())


class KnowledgeChunkRepository(OrgScopedRepository[KnowledgeChunk]):
    model = KnowledgeChunk

    async def list_for_document(self, document_id: uuid.UUID, *, only_unembedded: bool = False) -> list[KnowledgeChunk]:
        stmt = select(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
        if only_unembedded:
            stmt = stmt.where(KnowledgeChunk.embedding.is_(None))
        return list(await self._all(stmt.order_by(KnowledgeChunk.chunk_index)))

    async def nearest(
        self, org_id: uuid.UUID, vector: list[float], *, limit: int
    ) -> list[tuple[KnowledgeChunk, KnowledgeDocument, float]]:
        distance = KnowledgeChunk.embedding.cosine_distance(vector)
        stmt = (
            select(KnowledgeChunk, KnowledgeDocument, distance.label("d"))
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.organization_id == org_id,
                KnowledgeDocument.status == "ready",
                KnowledgeChunk.embedding.is_not(None),
            )
            .order_by(distance)
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        return [(c, d, 1.0 - float(dist)) for c, d, dist in rows]


class AgentHttpToolRepository(OrgScopedRepository[AgentHttpTool]):
    model = AgentHttpTool

    async def list_for_org(self, org_id: uuid.UUID, *, only_enabled: bool = False) -> list[AgentHttpTool]:
        stmt = select(AgentHttpTool).where(self._org_filter(org_id))
        if only_enabled:
            stmt = stmt.where(AgentHttpTool.enabled.is_(True))
        return list(await self._all(stmt.order_by(AgentHttpTool.name)))

    async def get_by_name(self, org_id: uuid.UUID, name: str) -> AgentHttpTool | None:
        return await self._one(
            select(AgentHttpTool).where(AgentHttpTool.organization_id == org_id, AgentHttpTool.name == name)
        )


def _norm_title(value: str) -> str:
    import re

    value = re.sub(r"\.(pdf|docx?|txt|md|markdown)$", "", value.strip(), flags=re.IGNORECASE)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", value.lower()).split())
