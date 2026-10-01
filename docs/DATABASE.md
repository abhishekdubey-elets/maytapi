# OpenMaytapi — Database Design

PostgreSQL 16. All primary keys are UUID v4 (`gen_random_uuid()`), all timestamps are `timestamptz` in UTC.
Tenant-owned tables carry `organization_id` (indexed) and are always queried through an org-scoped
repository. Soft-deletable tables carry `deleted_at`.

## 1. Entity–relationship diagram

```mermaid
erDiagram
    ORGANIZATION ||--o{ MEMBERSHIP : has
    USER         ||--o{ MEMBERSHIP : "belongs via"
    ROLE         ||--o{ MEMBERSHIP : grants
    ROLE         ||--o{ ROLE_PERMISSION : has
    PERMISSION   ||--o{ ROLE_PERMISSION : in
    ORGANIZATION ||--o{ API_KEY : owns
    ORGANIZATION ||--o{ DEVICE : owns
    DEVICE       ||--|| SESSION : "current"
    DEVICE       ||--o{ MESSAGE : sends_receives
    MESSAGE      ||--o{ MEDIA : attaches
    ORGANIZATION ||--o{ WEBHOOK_ENDPOINT : configures
    WEBHOOK_ENDPOINT ||--o{ WEBHOOK_DELIVERY : produces
    EVENT        ||--o{ WEBHOOK_DELIVERY : triggers
    ORGANIZATION ||--o{ AUDIT_LOG : records
    USER         ||--o{ AUDIT_LOG : actor
    ORGANIZATION ||--o{ USAGE_RECORD : accrues
    PLAN         ||--o{ SUBSCRIPTION : priced_by
    ORGANIZATION ||--o{ SUBSCRIPTION : subscribes
    SUBSCRIPTION ||--o{ INVOICE : bills
    ORGANIZATION ||--o{ BULK_JOB : launches
    BULK_JOB     ||--o{ BULK_JOB_ITEM : contains
    ORGANIZATION ||--o{ NOTIFICATION : queued_for
    USER         ||--o{ REFRESH_TOKEN : holds
    USER         ||--o{ MFA_CREDENTIAL : secures
    ORGANIZATION ||--o{ INVITATION : sends

    ORGANIZATION {
        uuid id PK
        string name
        string slug UK
        string billing_email
        enum   status "active|suspended|deleted"
        uuid   default_plan_id FK
        jsonb  settings
        timestamptz created_at
        timestamptz deleted_at
    }
    USER {
        uuid id PK
        string email UK
        string password_hash "argon2id, nullable for oauth-only"
        string full_name
        bool   is_email_verified
        bool   is_superadmin
        enum   status "active|disabled"
        string avatar_url
        timestamptz last_login_at
        timestamptz created_at
    }
    MEMBERSHIP {
        uuid id PK
        uuid organization_id FK
        uuid user_id FK
        uuid role_id FK
        enum status "active|invited|revoked"
        timestamptz created_at
    }
    ROLE {
        uuid id PK
        uuid organization_id FK "null = system role"
        string name "owner|admin|developer|member|viewer"
        bool is_system
    }
    PERMISSION {
        uuid id PK
        string code UK "messages:send, devices:write, billing:read..."
        string description
    }
    ROLE_PERMISSION {
        uuid role_id FK
        uuid permission_id FK
    }
    API_KEY {
        uuid id PK
        uuid organization_id FK
        uuid created_by FK
        string name
        string prefix "om_live_xxxx (lookup)"
        string key_hash "argon2id of full secret"
        jsonb  scopes
        jsonb  ip_allowlist
        int    rate_limit_per_min
        timestamptz expires_at
        timestamptz last_used_at
        timestamptz revoked_at
        timestamptz created_at
    }
    DEVICE {
        uuid id PK
        uuid organization_id FK
        string name
        string phone_number "e164, set on connect"
        string wa_jid
        enum   status "initializing|qr|connected|disconnected|banned|expired"
        string bridge_node "affinity"
        jsonb  meta "battery, platform, push_name"
        timestamptz last_seen_at
        timestamptz created_at
        timestamptz deleted_at
    }
    SESSION {
        uuid id PK
        uuid device_id FK
        bytea creds_encrypted "envelope-encrypted Baileys auth state"
        string dek_id "KMS/data-encryption-key ref"
        enum   state "pending|active|stale|revoked"
        timestamptz last_heartbeat_at
        timestamptz expires_at
        timestamptz created_at
    }
    MESSAGE {
        uuid id PK
        uuid organization_id FK
        uuid device_id FK
        string wa_message_id
        string client_ref "idempotency"
        enum   direction "inbound|outbound"
        enum   type "text|image|video|audio|document|sticker|location|contact|poll|reaction"
        string chat_jid
        string from_jid
        string to_jid
        jsonb  payload "text/body, caption, coords, poll opts..."
        enum   status "queued|sent|delivered|read|failed|received"
        string error
        timestamptz timestamp
        timestamptz created_at
    }
    MEDIA {
        uuid id PK
        uuid organization_id FK
        uuid message_id FK
        string storage_key
        string mime_type
        bigint size_bytes
        string sha256
        string filename
        int    width
        int    height
        int    duration_ms
        enum   status "pending|stored|failed"
        timestamptz created_at
    }
    WEBHOOK_ENDPOINT {
        uuid id PK
        uuid organization_id FK
        string url
        string secret "for HMAC"
        jsonb  events "subscribed event types"
        bool   is_active
        int    failure_count
        timestamptz disabled_at
        timestamptz created_at
    }
    EVENT {
        uuid id PK
        uuid organization_id FK
        uuid device_id FK
        string type "message.received, message.status, connection.update..."
        jsonb  data
        timestamptz created_at
    }
    WEBHOOK_DELIVERY {
        uuid id PK
        uuid organization_id FK
        uuid endpoint_id FK
        uuid event_id FK
        int    attempt
        int    max_attempts
        enum   status "pending|delivering|delivered|failed|dead"
        int    response_status
        string response_body_snippet
        int    duration_ms
        timestamptz next_retry_at
        timestamptz delivered_at
        timestamptz created_at
    }
    AUDIT_LOG {
        uuid id PK
        uuid organization_id FK
        uuid actor_user_id FK
        string action "device.create, apikey.revoke..."
        string target_type
        string target_id
        inet   ip
        string user_agent
        jsonb  metadata
        timestamptz created_at
    }
    USAGE_RECORD {
        uuid id PK
        uuid organization_id FK
        date   day
        string metric "messages_sent, messages_received, api_requests, storage_bytes, webhook_deliveries"
        bigint value
        timestamptz updated_at
    }
    PLAN {
        uuid id PK
        string code UK "free|developer|business|enterprise"
        string name
        int    price_cents_month
        string stripe_price_id
        int    included_messages
        int    max_devices
        int    max_team
        int    rate_limit_per_min
        int    webhook_endpoints
        bigint storage_bytes
        jsonb  features
        bool   is_active
    }
    SUBSCRIPTION {
        uuid id PK
        uuid organization_id FK
        uuid plan_id FK
        string stripe_customer_id
        string stripe_subscription_id
        enum   status "trialing|active|past_due|canceled|incomplete"
        timestamptz trial_end
        timestamptz current_period_start
        timestamptz current_period_end
        bool   cancel_at_period_end
        timestamptz created_at
    }
    INVOICE {
        uuid id PK
        uuid organization_id FK
        uuid subscription_id FK
        string stripe_invoice_id
        int    amount_due_cents
        int    amount_paid_cents
        string currency
        enum   status "draft|open|paid|void|uncollectible"
        string hosted_invoice_url
        string pdf_url
        timestamptz period_start
        timestamptz period_end
        timestamptz created_at
    }
    BULK_JOB {
        uuid id PK
        uuid organization_id FK
        uuid device_id FK
        uuid created_by FK
        string name
        enum   status "pending|running|paused|completed|failed|canceled"
        int    total
        int    processed
        int    succeeded
        int    failed
        int    rate_per_min
        jsonb  template
        timestamptz started_at
        timestamptz finished_at
        timestamptz created_at
    }
    BULK_JOB_ITEM {
        uuid id PK
        uuid job_id FK
        uuid organization_id FK
        string to
        jsonb  variables
        enum   status "pending|sent|failed|skipped"
        uuid   message_id FK
        string error
        int    attempt
        timestamptz processed_at
    }
    NOTIFICATION {
        uuid id PK
        uuid organization_id FK
        uuid user_id FK
        string channel "email|inapp"
        string template
        jsonb  context
        enum   status "queued|sent|failed"
        timestamptz sent_at
        timestamptz created_at
    }
    REFRESH_TOKEN {
        uuid id PK
        uuid user_id FK
        string token_hash
        string device_label
        inet   ip
        timestamptz expires_at
        timestamptz revoked_at
        timestamptz created_at
    }
    MFA_CREDENTIAL {
        uuid id PK
        uuid user_id FK
        enum   type "totp"
        string secret_encrypted
        jsonb  recovery_codes_hashed
        bool   is_active
        timestamptz created_at
    }
    INVITATION {
        uuid id PK
        uuid organization_id FK
        uuid role_id FK
        uuid invited_by FK
        string email
        string token_hash
        enum   status "pending|accepted|expired|revoked"
        timestamptz expires_at
        timestamptz created_at
    }
```

## 2. Notes on modeling choices

- **Roles/Permissions (RBAC).** System roles (`owner`, `admin`, `developer`, `member`, `viewer`) seed with a
  fixed permission set; orgs may define custom roles (`organization_id != null`). Authorization is
  permission-based, not role-string based — endpoints require a `permission code`, and the role→permission
  join resolves it. This keeps RBAC extensible.
- **Sessions vs Devices.** A `DEVICE` is the durable tenant object (name, phone, org). A `SESSION` holds the
  volatile, encrypted WhatsApp auth state for that device and the heartbeat/expiry lifecycle, so rotating or
  re-scanning a device doesn't churn the device row or its message history.
- **Message queue metadata / background jobs.** Transient broker state lives in Redis Streams (consumer
  groups, pending entries). Durable, user-visible job state lives in `BULK_JOB`/`BULK_JOB_ITEM` and
  `WEBHOOK_DELIVERY`. `EVENT` is the immutable event journal that webhook deliveries derive from — enabling
  replay.
- **Usage.** `USAGE_RECORD` is a per-org/per-day/per-metric rollup written by the `usage-rollup` worker,
  cheap to chart and to meter against `PLAN` limits and Stripe usage records.
- **Idempotency.** Outbound messages carry `client_ref` (from the `Idempotency-Key` header); a partial unique
  index `(organization_id, client_ref)` where `client_ref is not null` prevents duplicate sends.

## 3. Important indexes

```sql
CREATE UNIQUE INDEX uq_org_slug            ON organization (slug) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX uq_user_email          ON "user" (lower(email));
CREATE UNIQUE INDEX uq_membership_org_user ON membership (organization_id, user_id) WHERE status <> 'revoked';
CREATE INDEX        ix_apikey_prefix       ON api_key (prefix);
CREATE INDEX        ix_device_org_status   ON device (organization_id, status) WHERE deleted_at IS NULL;
CREATE INDEX        ix_message_org_created ON message (organization_id, created_at DESC);
CREATE INDEX        ix_message_device_ts   ON message (device_id, timestamp DESC);
CREATE UNIQUE INDEX uq_message_client_ref  ON message (organization_id, client_ref) WHERE client_ref IS NOT NULL;
CREATE INDEX        ix_wh_delivery_retry   ON webhook_delivery (status, next_retry_at) WHERE status IN ('pending','failed');
CREATE UNIQUE INDEX uq_usage_key           ON usage_record (organization_id, day, metric);
CREATE INDEX        ix_audit_org_created   ON audit_log (organization_id, created_at DESC);
```

## 4. Migration strategy

Alembic. Baseline migration creates enums + all tables + indexes. Subsequent changes are additive and
reversible; destructive changes ship as two-phase (add nullable → backfill → enforce). CI runs
`alembic upgrade head` against an ephemeral Postgres and asserts `alembic check` shows no drift from models.


## AI agent tables

All tenant-owned (`organization_id`), added by migration `8fe337fd96c0` (requires the `vector` extension):

| Table | Purpose |
|---|---|
| `agent_config` | org default (`device_id` NULL, partial unique index) + per-device overrides |
| `agent_contact` | WhatsApp counterpart per device (`UNIQUE(device_id, jid)`), pause/block state |
| `agent_conversation` | bounded episode of a chat; transcript = `message` rows of the chat since `created_at` |
| `agent_run` / `agent_step` | one run per inbound message (`trigger_message_id` UNIQUE), safe execution metadata, tokens, cost |
| `agent_tool_call` | every proposed tool call with status, args, result/error, latency |
| `agent_approval` | high-risk actions awaiting a human decision (code, args hash, expiry) |
| `agent_memory` | per-contact long-term memory, `vector(1536)` + HNSW cosine index |
| `knowledge_document` / `knowledge_chunk` | org knowledge base, `vector(1536)` + HNSW cosine index |
| `agent_http_tool` | org-defined HTTPS tools (schema, URL, risk, roles, signing secret) |
