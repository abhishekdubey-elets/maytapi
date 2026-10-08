"""Message and Media repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select

from app.domain.enums import MessageDirection, MessageStatus, MessageType
from app.models.message import Media, Message
from app.repositories.base import OrgScopedRepository
from app.repositories.pagination import PageResult, keyset_paginate


class MessageRepository(OrgScopedRepository[Message]):
    model = Message

    async def get_by_client_ref(self, organization_id: uuid.UUID, client_ref: str) -> Message | None:
        stmt = select(Message).where(Message.organization_id == organization_id, Message.client_ref == client_ref)
        return await self._one(stmt)

    async def existing_wa_ids(self, device_id: uuid.UUID, wa_message_ids: list[str]) -> set[str]:
        if not wa_message_ids:
            return set()
        stmt = select(Message.wa_message_id).where(
            Message.device_id == device_id, Message.wa_message_id.in_(wa_message_ids)
        )
        return {row for row in (await self.session.execute(stmt)).scalars() if row}

    async def get_by_wa_id(self, device_id: uuid.UUID, wa_message_id: str) -> Message | None:
        stmt = select(Message).where(Message.device_id == device_id, Message.wa_message_id == wa_message_id)
        return await self._one(stmt)

    async def count_sent_today(self, device_id: uuid.UUID) -> int:
        """Outbound messages this device has sent since UTC midnight.

        Drives the bulk daily cap. Counts *all* outbound traffic, not just bulk, because WhatsApp
        judges the number's total behaviour -- a campaign plus heavy manual sending is what gets a
        number flagged, and a bulk-only counter would miss half the picture.
        """
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(func.count())
            .select_from(Message)
            .where(
                Message.device_id == device_id,
                Message.direction == MessageDirection.OUTBOUND,
                Message.created_at >= start,
            )
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def list_conversations(
        self, organization_id: uuid.UUID, *, device_id: uuid.UUID | None = None, limit: int = 100
    ) -> list[Message]:
        """Return the latest message per chat (the conversation list), most-recent chat first.

        Uses PostgreSQL ``DISTINCT ON (chat_jid)`` to collapse each chat to its newest message.
        """
        stmt = select(Message).where(Message.organization_id == organization_id, Message.chat_jid.isnot(None))
        if device_id is not None:
            stmt = stmt.where(Message.device_id == device_id)
        stmt = stmt.distinct(Message.chat_jid).order_by(Message.chat_jid, Message.created_at.desc())
        rows = list(await self._all(stmt))
        rows.sort(key=lambda m: m.created_at, reverse=True)
        return rows[:limit]

    async def find_person(
        self, organization_id: uuid.UUID, needle: str, *, device_id: uuid.UUID | None = None
    ) -> tuple[list[str], list[str], dict[str, str]]:
        """Resolve a contact by name or phone digits -> (private chat jids, group participant ids, id -> name)."""
        digits = "".join(ch for ch in needle if ch.isdigit())
        base = [Message.organization_id == organization_id]
        if device_id is not None:
            base.append(Message.device_id == device_id)
        name_col = func.coalesce(Message.payload["chat_name"].astext, Message.payload["push_name"].astext)
        private = select(Message.chat_jid, name_col).where(
            *base, ~Message.chat_jid.like("%@g.us"), ~Message.chat_jid.like("%@broadcast")
        )
        group = select(Message.payload["participant"].astext, Message.payload["push_name"].astext).where(
            *base, Message.chat_jid.like("%@g.us"), Message.payload["participant"].astext.isnot(None)
        )
        if len(digits) >= 6:
            private = private.where(Message.chat_jid.like(f"%{digits[-10:]}%"))
            group = group.where(Message.payload["participant"].astext.like(f"%{digits[-10:]}%"))
        else:
            pattern = f"%{needle.strip()}%"
            private = private.where(
                or_(
                    Message.payload["chat_name"].astext.ilike(pattern),
                    Message.payload["push_name"].astext.ilike(pattern),
                )
            )
            group = group.where(Message.payload["push_name"].astext.ilike(pattern))
        names: dict[str, str] = {}
        for jid, name in (await self.session.execute(private.distinct().limit(50))).all():
            names.setdefault(jid, name or jid)
        participants: dict[str, str] = {}
        for pid, name in (await self.session.execute(group.distinct().limit(50))).all():
            participants.setdefault(pid, name or pid)
        return list(names), list(participants), {**participants, **names}

    async def paginate(
        self,
        organization_id: uuid.UUID,
        *,
        limit: int = 50,
        cursor: str | None = None,
        device_id: uuid.UUID | None = None,
        chat_jid: str | None = None,
        direction: MessageDirection | None = None,
        type_: MessageType | None = None,
        status: MessageStatus | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        search: str | None = None,
        exclude_broadcasts: bool = False,
        chat_kind: str | None = None,
        chat_jids: list[str] | None = None,
        person: tuple[list[str], list[str]] | None = None,
    ) -> PageResult[Message]:
        stmt = select(Message).where(Message.organization_id == organization_id)
        if exclude_broadcasts:
            # WhatsApp Status stories ("status@broadcast") and channels aren't conversations.
            stmt = stmt.where(~Message.chat_jid.like("%@broadcast"), ~Message.chat_jid.like("%@newsletter"))
        if chat_kind == "group":
            stmt = stmt.where(Message.chat_jid.like("%@g.us"))
        elif chat_kind == "private":
            stmt = stmt.where(~Message.chat_jid.like("%@g.us"))
        if chat_jids is not None:
            stmt = stmt.where(Message.chat_jid.in_(chat_jids))
        if person is not None:
            # One person: their private chat, plus (when not only outbound) what they wrote inside groups.
            private_jids, participants = person
            clauses = [Message.chat_jid.in_(private_jids)] if private_jids else []
            if participants and direction != MessageDirection.OUTBOUND:
                clauses.append(
                    and_(
                        Message.chat_jid.like("%@g.us"),
                        Message.direction == MessageDirection.INBOUND,
                        Message.payload["participant"].astext.in_(participants),
                    )
                )
            stmt = stmt.where(or_(*clauses)) if clauses else stmt.where(Message.id.is_(None))
        if device_id is not None:
            stmt = stmt.where(Message.device_id == device_id)
        if chat_jid:
            stmt = stmt.where(Message.chat_jid == chat_jid)
        if direction is not None:
            stmt = stmt.where(Message.direction == direction)
        if type_ is not None:
            stmt = stmt.where(Message.type == type_)
        if status is not None:
            stmt = stmt.where(Message.status == status)
        if since is not None:
            stmt = stmt.where(Message.created_at >= since)
        if until is not None:
            stmt = stmt.where(Message.created_at <= until)
        if search:
            # Search the JSON text body (indexable later with a GIN/pg_trgm expression index).
            stmt = stmt.where(Message.payload["text"].astext.ilike(f"%{search}%"))
        return await keyset_paginate(self.session, stmt, Message, limit=limit, cursor=cursor)


class MediaRepository(OrgScopedRepository[Media]):
    model = Media

    async def get_by_sha256(self, organization_id: uuid.UUID, sha256: str) -> Media | None:
        stmt = select(Media).where(Media.organization_id == organization_id, Media.sha256 == sha256)
        return await self._one(stmt)

    async def paginate(
        self, organization_id: uuid.UUID, *, limit: int = 50, cursor: str | None = None, mime_prefix: str | None = None
    ) -> PageResult[Media]:
        """Cursor-paginated media library for an organization, newest first."""
        stmt = select(Media).where(Media.organization_id == organization_id)
        if mime_prefix:
            stmt = stmt.where(Media.mime_type.ilike(f"{mime_prefix}%"))
        return await keyset_paginate(self.session, stmt, Media, limit=limit, cursor=cursor)
