"""ORM models. Importing this package registers every table on ``Base.metadata``.

Alembic's ``env.py`` imports ``app.models`` so autogenerate sees the full schema.
"""

from __future__ import annotations

from app.db.base import Base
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
from app.models.api_key import ApiKey
from app.models.audit import AuditLog
from app.models.billing import Invoice, Plan, Subscription
from app.models.bulk import BulkJob, BulkJobItem
from app.models.device import Device, DeviceContact, Session
from app.models.employee import (
    EmployeeConversation,
    EmployeeIdentity,
    EmployeeInboundEvent,
    EmployeeLinkCode,
    EmployeeMessage,
    EmployeeSettings,
)
from app.models.message import Media, Message
from app.models.notification import Notification
from app.models.organization import (
    Invitation,
    Membership,
    Organization,
    Permission,
    Role,
    role_permission,
)
from app.models.usage import UsageRecord
from app.models.user import MfaCredential, RefreshToken, User
from app.models.webhook import Event, WebhookDelivery, WebhookEndpoint

__all__ = [
    "AgentApproval",
    "AgentConfig",
    "AgentContact",
    "AgentConversation",
    "AgentHttpTool",
    "AgentMemory",
    "AgentRun",
    "AgentStep",
    "AgentToolCall",
    "ApiKey",
    "AuditLog",
    "Base",
    "BulkJob",
    "BulkJobItem",
    "Device",
    "DeviceContact",
    "EmployeeConversation",
    "EmployeeIdentity",
    "EmployeeInboundEvent",
    "EmployeeLinkCode",
    "EmployeeMessage",
    "EmployeeSettings",
    "Event",
    "Invitation",
    "Invoice",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "Media",
    "Membership",
    "Message",
    "MfaCredential",
    "Notification",
    "Organization",
    "Permission",
    "Plan",
    "RefreshToken",
    "Role",
    "Session",
    "Subscription",
    "UsageRecord",
    "User",
    "WebhookDelivery",
    "WebhookEndpoint",
    "role_permission",
]
