"""RBAC permission catalog and default system-role grants.

Authorization is permission-based. Endpoints require a permission *code*; a member's role resolves to a set
of codes. API keys carry a subset of message/device/webhook scopes independently of the acting user.
"""

from __future__ import annotations

from app.domain.enums import SystemRole


class Permission:
    """Canonical permission codes (``resource:action``)."""

    ORG_READ = "org:read"
    ORG_WRITE = "org:write"
    ORG_DELETE = "org:delete"

    MEMBERS_READ = "members:read"
    MEMBERS_INVITE = "members:invite"
    MEMBERS_WRITE = "members:write"

    ROLES_READ = "roles:read"
    ROLES_WRITE = "roles:write"

    APIKEYS_READ = "apikeys:read"
    APIKEYS_WRITE = "apikeys:write"

    DEVICES_READ = "devices:read"
    DEVICES_WRITE = "devices:write"

    MESSAGES_READ = "messages:read"
    MESSAGES_SEND = "messages:send"
    MESSAGES_DELETE = "messages:delete"

    MEDIA_READ = "media:read"
    MEDIA_WRITE = "media:write"

    WEBHOOKS_READ = "webhooks:read"
    WEBHOOKS_WRITE = "webhooks:write"

    BULK_READ = "bulk:read"
    BULK_WRITE = "bulk:write"

    ANALYTICS_READ = "analytics:read"
    USAGE_READ = "usage:read"
    AUDIT_READ = "audit:read"

    BILLING_READ = "billing:read"
    BILLING_WRITE = "billing:write"

    AGENT_READ = "agent:read"
    AGENT_WRITE = "agent:write"
    AGENT_APPROVE = "agent:approve"


ALL_PERMISSIONS: dict[str, str] = {
    Permission.ORG_READ: "View organization details",
    Permission.ORG_WRITE: "Update organization settings",
    Permission.ORG_DELETE: "Delete the organization",
    Permission.MEMBERS_READ: "View team members",
    Permission.MEMBERS_INVITE: "Invite team members",
    Permission.MEMBERS_WRITE: "Manage or remove team members",
    Permission.ROLES_READ: "View roles",
    Permission.ROLES_WRITE: "Manage custom roles",
    Permission.APIKEYS_READ: "View API keys",
    Permission.APIKEYS_WRITE: "Create, rotate and revoke API keys",
    Permission.DEVICES_READ: "View devices",
    Permission.DEVICES_WRITE: "Connect, reconnect and delete devices",
    Permission.MESSAGES_READ: "Read messages",
    Permission.MESSAGES_SEND: "Send messages",
    Permission.MESSAGES_DELETE: "Delete messages",
    Permission.MEDIA_READ: "Read media",
    Permission.MEDIA_WRITE: "Upload media",
    Permission.WEBHOOKS_READ: "View webhook endpoints and deliveries",
    Permission.WEBHOOKS_WRITE: "Manage webhook endpoints",
    Permission.BULK_READ: "View bulk jobs",
    Permission.BULK_WRITE: "Create and control bulk jobs",
    Permission.ANALYTICS_READ: "View analytics",
    Permission.USAGE_READ: "View usage",
    Permission.AUDIT_READ: "View audit logs",
    Permission.BILLING_READ: "View billing",
    Permission.BILLING_WRITE: "Manage billing and subscriptions",
    Permission.AGENT_READ: "View AI agent configuration, conversations, runs and knowledge base",
    Permission.AGENT_WRITE: "Configure the AI agent, its tools and knowledge base",
    Permission.AGENT_APPROVE: "Approve or reject high-risk AI agent actions",
}

_READ_ONLY = {
    Permission.ORG_READ,
    Permission.MEMBERS_READ,
    Permission.ROLES_READ,
    Permission.APIKEYS_READ,
    Permission.DEVICES_READ,
    Permission.MESSAGES_READ,
    Permission.MEDIA_READ,
    Permission.WEBHOOKS_READ,
    Permission.BULK_READ,
    Permission.ANALYTICS_READ,
    Permission.USAGE_READ,
    Permission.AUDIT_READ,
    Permission.BILLING_READ,
    Permission.AGENT_READ,
}

_DEVELOPER = _READ_ONLY | {
    Permission.APIKEYS_WRITE,
    Permission.DEVICES_WRITE,
    Permission.MESSAGES_SEND,
    Permission.MESSAGES_DELETE,
    Permission.MEDIA_WRITE,
    Permission.WEBHOOKS_WRITE,
    Permission.BULK_WRITE,
    Permission.AGENT_WRITE,
}

_ADMIN = _DEVELOPER | {
    Permission.AGENT_APPROVE,
    Permission.ORG_WRITE,
    Permission.MEMBERS_INVITE,
    Permission.MEMBERS_WRITE,
    Permission.ROLES_WRITE,
    Permission.BILLING_READ,
}

_OWNER = set(ALL_PERMISSIONS.keys())

ROLE_PERMISSIONS: dict[SystemRole, set[str]] = {
    SystemRole.OWNER: _OWNER,
    SystemRole.ADMIN: _ADMIN,
    SystemRole.DEVELOPER: _DEVELOPER,
    SystemRole.MEMBER: _READ_ONLY | {Permission.MESSAGES_SEND, Permission.MEDIA_WRITE},
    SystemRole.VIEWER: _READ_ONLY,
}

# Scopes assignable to API keys (subset that makes sense for machine callers).
API_KEY_SCOPES: set[str] = {
    Permission.MESSAGES_SEND,
    Permission.MESSAGES_READ,
    Permission.MESSAGES_DELETE,
    Permission.DEVICES_READ,
    Permission.DEVICES_WRITE,
    Permission.MEDIA_READ,
    Permission.MEDIA_WRITE,
    Permission.WEBHOOKS_READ,
    Permission.WEBHOOKS_WRITE,
    Permission.BULK_READ,
    Permission.BULK_WRITE,
    Permission.ANALYTICS_READ,
    Permission.USAGE_READ,
    Permission.AGENT_READ,
    Permission.AGENT_WRITE,
}


def permissions_for_role(role: SystemRole) -> set[str]:
    return set(ROLE_PERMISSIONS.get(role, set()))
