"""Unit of Work.

A UoW owns a single :class:`AsyncSession`, exposes lazily-constructed repositories, and provides the
transaction boundary. Services take a UoW, mutate through its repositories, and call ``commit()``; on any
exception the context manager rolls back. This keeps transaction control in one place and out of routers.
"""

from __future__ import annotations

from types import TracebackType
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionFactory
from app.repositories.agent import (
    AgentApprovalRepository,
    AgentConfigRepository,
    AgentContactRepository,
    AgentConversationRepository,
    AgentHttpToolRepository,
    AgentMemoryRepository,
    AgentRunRepository,
    AgentStepRepository,
    AgentToolCallRepository,
    KnowledgeChunkRepository,
    KnowledgeDocumentRepository,
)
from app.repositories.api_keys import ApiKeyRepository
from app.repositories.audit import AuditRepository
from app.repositories.billing import InvoiceRepository, PlanRepository, SubscriptionRepository
from app.repositories.bulk import BulkJobItemRepository, BulkJobRepository
from app.repositories.devices import DeviceContactRepository, DeviceRepository, SessionRepository
from app.repositories.employee import (
    EmployeeConversationRepository,
    EmployeeIdentityRepository,
    EmployeeInboundEventRepository,
    EmployeeLinkCodeRepository,
    EmployeeMessageRepository,
    EmployeeSettingsRepository,
)
from app.repositories.messages import MediaRepository, MessageRepository
from app.repositories.notifications import NotificationRepository
from app.repositories.organizations import (
    InvitationRepository,
    MembershipRepository,
    OrganizationRepository,
    PermissionRepository,
    RoleRepository,
)
from app.repositories.usage import UsageRepository
from app.repositories.users import MfaRepository, RefreshTokenRepository, UserRepository
from app.repositories.webhooks import (
    EventRepository,
    WebhookDeliveryRepository,
    WebhookEndpointRepository,
)


class UnitOfWork:
    """Transactional unit of work exposing all repositories."""

    def __init__(self, session: AsyncSession | None = None) -> None:
        self._external_session = session is not None
        self.session: AsyncSession = session or SessionFactory()
        self._repos: dict[str, Any] = {}

    # --- lifecycle ---------------------------------------------------------
    async def __aenter__(self) -> UnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None:
                await self.rollback()
        finally:
            if not self._external_session:
                await self.session.close()

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush(self) -> None:
        await self.session.flush()

    def _repo(self, key: str, cls: type[Any]) -> Any:
        if key not in self._repos:
            self._repos[key] = cls(self.session)
        return self._repos[key]

    # --- repositories (lazy) ----------------------------------------------
    @property
    def users(self) -> UserRepository:
        return self._repo("users", UserRepository)

    @property
    def refresh_tokens(self) -> RefreshTokenRepository:
        return self._repo("refresh_tokens", RefreshTokenRepository)

    @property
    def mfa(self) -> MfaRepository:
        return self._repo("mfa", MfaRepository)

    @property
    def organizations(self) -> OrganizationRepository:
        return self._repo("organizations", OrganizationRepository)

    @property
    def memberships(self) -> MembershipRepository:
        return self._repo("memberships", MembershipRepository)

    @property
    def roles(self) -> RoleRepository:
        return self._repo("roles", RoleRepository)

    @property
    def permissions(self) -> PermissionRepository:
        return self._repo("permissions", PermissionRepository)

    @property
    def invitations(self) -> InvitationRepository:
        return self._repo("invitations", InvitationRepository)

    @property
    def api_keys(self) -> ApiKeyRepository:
        return self._repo("api_keys", ApiKeyRepository)

    @property
    def plans(self) -> PlanRepository:
        return self._repo("plans", PlanRepository)

    @property
    def subscriptions(self) -> SubscriptionRepository:
        return self._repo("subscriptions", SubscriptionRepository)

    @property
    def invoices(self) -> InvoiceRepository:
        return self._repo("invoices", InvoiceRepository)

    @property
    def usage(self) -> UsageRepository:
        return self._repo("usage", UsageRepository)

    @property
    def audit(self) -> AuditRepository:
        return self._repo("audit", AuditRepository)

    @property
    def devices(self) -> DeviceRepository:
        return self._repo("devices", DeviceRepository)

    @property
    def device_contacts(self) -> DeviceContactRepository:
        return self._repo("device_contacts", DeviceContactRepository)

    @property
    def sessions(self) -> SessionRepository:
        return self._repo("sessions", SessionRepository)

    @property
    def messages(self) -> MessageRepository:
        return self._repo("messages", MessageRepository)

    @property
    def media(self) -> MediaRepository:
        return self._repo("media", MediaRepository)

    @property
    def webhook_endpoints(self) -> WebhookEndpointRepository:
        return self._repo("webhook_endpoints", WebhookEndpointRepository)

    @property
    def events(self) -> EventRepository:
        return self._repo("events", EventRepository)

    @property
    def webhook_deliveries(self) -> WebhookDeliveryRepository:
        return self._repo("webhook_deliveries", WebhookDeliveryRepository)

    @property
    def bulk_jobs(self) -> BulkJobRepository:
        return self._repo("bulk_jobs", BulkJobRepository)

    @property
    def bulk_items(self) -> BulkJobItemRepository:
        return self._repo("bulk_items", BulkJobItemRepository)

    @property
    def notifications(self) -> NotificationRepository:
        return self._repo("notifications", NotificationRepository)

    # --- AI agent -----------------------------------------------------------
    @property
    def agent_configs(self) -> AgentConfigRepository:
        return self._repo("agent_configs", AgentConfigRepository)

    @property
    def agent_contacts(self) -> AgentContactRepository:
        return self._repo("agent_contacts", AgentContactRepository)

    @property
    def agent_conversations(self) -> AgentConversationRepository:
        return self._repo("agent_conversations", AgentConversationRepository)

    @property
    def agent_runs(self) -> AgentRunRepository:
        return self._repo("agent_runs", AgentRunRepository)

    @property
    def agent_steps(self) -> AgentStepRepository:
        return self._repo("agent_steps", AgentStepRepository)

    @property
    def agent_tool_calls(self) -> AgentToolCallRepository:
        return self._repo("agent_tool_calls", AgentToolCallRepository)

    @property
    def agent_approvals(self) -> AgentApprovalRepository:
        return self._repo("agent_approvals", AgentApprovalRepository)

    @property
    def agent_memories(self) -> AgentMemoryRepository:
        return self._repo("agent_memories", AgentMemoryRepository)

    @property
    def knowledge_documents(self) -> KnowledgeDocumentRepository:
        return self._repo("knowledge_documents", KnowledgeDocumentRepository)

    @property
    def knowledge_chunks(self) -> KnowledgeChunkRepository:
        return self._repo("knowledge_chunks", KnowledgeChunkRepository)

    @property
    def agent_http_tools(self) -> AgentHttpToolRepository:
        return self._repo("agent_http_tools", AgentHttpToolRepository)

    # --- AI employee ----------------------------------------------------------
    @property
    def employee_settings(self) -> EmployeeSettingsRepository:
        return self._repo("employee_settings", EmployeeSettingsRepository)

    @property
    def employee_identities(self) -> EmployeeIdentityRepository:
        return self._repo("employee_identities", EmployeeIdentityRepository)

    @property
    def employee_link_codes(self) -> EmployeeLinkCodeRepository:
        return self._repo("employee_link_codes", EmployeeLinkCodeRepository)

    @property
    def employee_events(self) -> EmployeeInboundEventRepository:
        return self._repo("employee_events", EmployeeInboundEventRepository)

    @property
    def employee_conversations(self) -> EmployeeConversationRepository:
        return self._repo("employee_conversations", EmployeeConversationRepository)

    @property
    def employee_messages(self) -> EmployeeMessageRepository:
        return self._repo("employee_messages", EmployeeMessageRepository)
