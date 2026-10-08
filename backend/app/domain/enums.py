"""Domain enumerations.

Pure Python ``StrEnum``s shared by ORM models, Pydantic schemas, and services. Storing enums as strings
(not native PG enums) keeps migrations painless — new values never require a DDL change.
"""

from __future__ import annotations

from enum import StrEnum


class OrgStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class MembershipStatus(StrEnum):
    ACTIVE = "active"
    INVITED = "invited"
    REVOKED = "revoked"


class SystemRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    DEVELOPER = "developer"
    MEMBER = "member"
    VIEWER = "viewer"


class DeviceStatus(StrEnum):
    INITIALIZING = "initializing"
    QR = "qr"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    BANNED = "banned"
    EXPIRED = "expired"


class SessionState(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    STALE = "stale"
    REVOKED = "revoked"


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageType(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENT = "document"
    STICKER = "sticker"
    LOCATION = "location"
    CONTACT = "contact"
    POLL = "poll"
    REACTION = "reaction"


class MessageStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    RECEIVED = "received"


class MediaStatus(StrEnum):
    PENDING = "pending"
    STORED = "stored"
    FAILED = "failed"


class WebhookDeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD = "dead"


class EventType(StrEnum):
    MESSAGE_RECEIVED = "message.received"
    MESSAGE_SENT = "message.sent"
    MESSAGE_DELIVERED = "message.delivered"
    MESSAGE_READ = "message.read"
    MESSAGE_REACTION = "message.reaction"
    PRESENCE_UPDATE = "presence.update"
    TYPING_UPDATE = "typing.update"
    MEDIA_RECEIVED = "media.received"
    GROUP_UPDATE = "group.update"
    CONNECTION_UPDATE = "connection.update"
    QR_UPDATED = "qr.updated"
    SESSION_EXPIRED = "session.expired"
    AGENT_REPLY_SENT = "agent.reply_sent"
    AGENT_HANDOFF = "agent.handoff"
    AGENT_APPROVAL_REQUESTED = "agent.approval_requested"


class SubscriptionStatus(StrEnum):
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    INCOMPLETE = "incomplete"


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    PAID = "paid"
    VOID = "void"
    UNCOLLECTIBLE = "uncollectible"


class BulkJobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class BulkItemStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class NotificationStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"


class InvitationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    REVOKED = "revoked"


class UsageMetric(StrEnum):
    MESSAGES_SENT = "messages_sent"
    MESSAGES_RECEIVED = "messages_received"
    API_REQUESTS = "api_requests"
    STORAGE_BYTES = "storage_bytes"
    WEBHOOK_DELIVERIES = "webhook_deliveries"


class PlanCode(StrEnum):
    FREE = "free"
    DEVELOPER = "developer"
    BUSINESS = "business"
    ENTERPRISE = "enterprise"


# ---------------------------------------------------------------------------- AI agent


class AgentRunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    AWAITING_APPROVAL = "awaiting_approval"
    LIMIT_REACHED = "limit_reached"
    FAILED = "failed"


class AgentRunSource(StrEnum):
    WHATSAPP = "whatsapp"
    PLAYGROUND = "playground"
    EMPLOYEE = "employee"


class ToolRisk(StrEnum):
    READ_ONLY = "read_only"
    LOW_RISK_WRITE = "low_risk_write"
    HIGH_RISK_WRITE = "high_risk_write"
    CRITICAL = "critical"  # destructive / irreversible: always approval, shorter expiry


class ToolCallStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INVALID = "invalid"
    DENIED = "denied"
    APPROVAL_REQUIRED = "approval_required"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EXECUTED = "executed"
    FAILED = "failed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ContactRole(StrEnum):
    """Role of the WhatsApp counterpart in a chat with an org's device."""

    CUSTOMER = "customer"  # the org's end customer (default)
    OPERATOR = "operator"  # org staff number listed in the agent config (can approve / use operator tools)
    EMPLOYEE = "employee"  # a linked OpenMaytapi user talking to the AI employee (acts with their RBAC permissions)


class AgentConversationStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class KnowledgeDocumentStatus(StrEnum):
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class EmployeeEventStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class EmployeeIdentityStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"
