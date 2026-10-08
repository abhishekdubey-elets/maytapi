# AI Employee — Repository Audit

**Goal:** turn OpenMaytapi into "an autonomous AI employee that lives inside WhatsApp and operates the platform".
Org staff message one official WhatsApp number. The agent acts **as that user**, with that user's RBAC
permissions, and does its work through OpenMaytapi's existing services.

This audit was written *before* any code change. It describes the codebase as of commit `d5f6682`.

---

## 1. Current architecture

| Plane | Runtime | Location | Notes |
|---|---|---|---|
| Control plane | FastAPI, SQLAlchemy 2 (async), Pydantic v2 | `backend/app` | Clean layering: `api` (routers, deps) → `services` → `repositories` + `db/uow.py` (Unit of Work) → `models` |
| WhatsApp bridge | Node 20 + Baileys (WhatsApp Web multi-device) | `bridge/` | Holds tenant devices' sessions; HTTP+WS contract in `docs/BRIDGE_PROTOCOL.md` |
| Workers | Celery on Redis | `backend/app/workers` | Queues: default, webhooks, bulk, media, usage, email, agent. Beat: webhook sweep, usage rollup, stale-device reaper, email queue, agent approval expiry/archiving |
| Dashboard | Next.js 14 App Router, TanStack Query, Tailwind | `frontend/` | Auth (JWT + refresh), org switcher, pages per capability, superadmin page |
| Data | PostgreSQL 16 (+ pgvector), Redis 7, S3/local storage | `deploy/postgres`, compose | Alembic migrations: baseline `881f4c24fb0e`, AI agent `8fe337fd96c0` |

**Request entry points:**
- `/api/v1/*`: public and dashboard API. JWT or API key, unified via `get_org_context`.
- `/internal/bridge/*`: bridge → control plane (shared token).
- `/health`, `/ready`, `/metrics`.

## 2. Existing services (business logic: the single source of truth)

| Service | File | Capabilities |
|---|---|---|
| `DeviceService` | `services/device_service.py` | create, QR, reconnect, logout, delete, connection updates, heartbeat |
| `MessageService` | `services/message_service.py` | `send_*` (10 types, idempotent `client_ref`, quota check), list/search, conversations, groups, mark read, inbound ingest, status application |
| `BulkService` | `services/bulk_service.py` | create jobs (JSON/CSV), get/list, pause, resume, cancel, items |
| `AnalyticsService` | `services/analytics_service.py` | overview (sent/received today/month, devices, deliveries, error rate), time series, usage |
| `WebhookService` | `services/webhook_service.py` | endpoint CRUD, test delivery, `record_event` fan-out |
| `BillingService` | `services/billing_service.py` | plans, subscription, invoices, Stripe checkout/portal/webhooks |
| `OrganizationService` | `services/organization_service.py` | org CRUD, members, invitations, roles |
| `ApiKeyService` | `services/api_key_service.py` | create, rotate, update, revoke |
| `AuthService` | `services/auth_service.py` | register, login, 2FA, refresh rotation, email verify, password reset |
| AI agent services | `services/agent/*` | customer-facing auto-reply agent (see §3) |

## 3. Existing AI capabilities (added in `d5f6682`)

A **customer-facing** agent auto-replies to a tenant's *customers* on the tenant's own Baileys devices. It is
reusable here:

| Component | File | Reuse for the AI employee? |
|---|---|---|
| LLM provider layer (OpenAI / Anthropic / mock), pricing, token estimation | `infra/llm/*` | **Yes, as is** |
| Embeddings (OpenAI / hashing mock) | `infra/embeddings/*` | **Yes, as is** |
| Bounded agent loop (steps, tool caps, dedupe, deadline, cost, daily tokens, safe step trail) | `services/agent/runtime.py` | **Yes.** Extract the loop so both agents share it |
| Tool contract + executor (validation, role check, approval gating, timeout, audit) | `services/agent/tools/*` | **Yes.** Extend with permission-code checks and a CRITICAL tier |
| Approvals (CAS, expiry, args hash, role re-check) | `services/agent/approvals.py`, `agent_approval` | **Yes.** Extend for user-owned approvals and permission re-checks |
| Prompt-injection envelopes + heuristics | `services/agent/security.py` | **Yes, as is** |
| Knowledge base (RAG: upload, chunk, embed, pgvector search, rerank) | `services/agent/knowledge.py` | **Yes, as is.** The spec says reuse existing RAG |
| Memory (summaries, per-contact pgvector memory) | `services/agent/memory.py` | Partly. Memories are keyed to a *contact*, so they need a per-user subject (phase 4) |
| Runs/steps/tool calls/approvals tables + dashboard pages | `models/agent.py`, `frontend/.../agent/*` | **Yes.** Employee runs appear in the same Runs/Approvals views |

**What the existing agent is NOT:**
- It has no identity link between a WhatsApp number and a platform *user*.
- It doesn't act with a user's RBAC permissions.
- It can't operate the platform: devices, bulk, analytics, webhooks, billing.
- It doesn't use the official Meta Cloud API.

## 4. Authentication and authorization (reused unchanged)

- **Users:** `user` table (email + Argon2 password, optional TOTP, `is_superadmin`). **There is no phone number on the user.**
- **Tenancy:** `organization` ← `membership(user, org, role, status)` → `role` → `permission` codes (`domain/permissions.py`, 29 codes, e.g. `devices:read`, `bulk:write`, `agent:approve`).
- **Request auth:** `api/deps.py` → `get_org_context` resolves JWT/API key → `OrgContext(org_id, permissions)`. Routes declare `require_any(Permission.X)`. Superadmins get every permission in an org they belong to.
- **Org isolation:** every tenant row has `organization_id`. `OrgScopedRepository.get_for_org` makes cross-tenant reads impossible by id.

**The AI employee must use exactly this:**
1. Resolve the WhatsApp number to a **linked user**.
2. Resolve that user's **active membership** in the linked org.
3. Use that membership's **role permission codes**. The same codes the REST routes require gate each tool.

There is no AI superuser.

## 5. Existing APIs (candidates for tools)

The permission column is copied from the existing route, so each tool requires exactly what the REST endpoint requires.

| Capability | Existing function | Route permission | Proposed tool | Risk |
|---|---|---|---|---|
| List/inspect devices | `uow.devices.list_for_org`, `DeviceService` | `devices:read` | `list_devices`, `get_device` | read-only |
| Reconnect a device | `DeviceService.reconnect` | `devices:write` | `reconnect_device` | low-risk write |
| Log out a device (drops the WA session) | `DeviceService.logout` | `devices:write` | `logout_device` | **critical** |
| Search messages / conversations | `uow.messages.paginate(search=…)`, `list_conversations` | `messages:read` | `search_messages`, `recent_conversations` | read-only |
| Send a WhatsApp message to a customer | `MessageService.send_text` | `messages:send` | `send_whatsapp_message` | **high** (external communication) |
| Bulk jobs status | `BulkService.list_jobs/get_job` | `bulk:read` | `list_bulk_jobs`, `get_bulk_job` | read-only |
| Pause a bulk job | `BulkService.pause` | `bulk:write` | `pause_bulk_job` | low-risk write |
| Resume / cancel a bulk job | `BulkService.resume/cancel` | `bulk:write` | `resume_bulk_job`, `cancel_bulk_job` | **high** |
| Analytics and usage | `AnalyticsService.overview/timeseries/usage` | `analytics:read` / `usage:read` | `analytics_overview`, `usage_summary` | read-only |
| Webhook health | `uow.webhook_deliveries.paginate_for_org`, endpoints | `webhooks:read` | `webhook_health` | read-only |
| Replay a failed delivery | existing replay route logic | `webhooks:write` | `replay_webhook_delivery` | low-risk write |
| Audit trail | `uow.audit.paginate` | `audit:read` | `search_audit_log` | read-only |
| Subscription and invoices | `BillingService.get_subscription/list_invoices` | `billing:read` | `billing_status` | read-only |
| Team | `OrganizationService.list_members` | `members:read` | `list_team` | read-only |
| Customer-agent oversight | agent runs/approvals repos | `agent:read` | `customer_agent_status` | read-only |
| Decide a customer-agent approval | `ApprovalService.approve/reject` | `agent:approve` | `decide_customer_agent_approval` | **high** |
| Company knowledge | `KnowledgeService.search` | `agent:read` | `knowledge_search` (existing tool) | read-only |

**Deliberately not exposed (explicit whitelist, not auto-exposure):**
- API-key creation and rotation (returns secrets);
- billing checkout and plan changes;
- member removal and role changes;
- org deletion;
- password and 2FA flows;
- device creation (needs a QR scan on a phone anyway).

## 6. Existing integrations

| Integration | What it does |
|---|---|
| Baileys bridge | Tenant devices |
| Stripe | Billing |
| SMTP | Email; `notification` table + `email.process_queue` beat task |
| S3 / R2 / MinIO / local | Storage |
| Outbound customer webhooks | HMAC-signed, retries, DLQ |
| Sentry, Prometheus, OpenTelemetry | Hooks present |
| OpenAI / Anthropic | Via `infra/llm` |

**Gap:** there is **no Meta WhatsApp Cloud API integration**. The spec requires it for the AI employee channel.

## 7. Database (relevant parts)

- **Identity:** `user`, `membership`, `role`, `permission`, `role_permission`, `organization`.
- **Product:** `device`, `session`, `message`, `media`, `bulk_job(_item)`, `webhook_endpoint`, `event`, `webhook_delivery`, `usage_record`, `subscription`, `plan`, `invoice`, `api_key`, `notification`, `audit_log`.
- **AI (existing):** `agent_config`, `agent_contact`, `agent_conversation`, `agent_run`, `agent_step`, `agent_tool_call`, `agent_approval`, `agent_memory`, `knowledge_document`, `knowledge_chunk`, `agent_http_tool`.

## 8. Observability, configuration, deployment, tests

| Area | Current state |
|---|---|
| Logging | `structlog` JSON with request/org/user correlation (`core/logging.py`); `audit_log` table with an `AuditRepository.record(...)` API |
| Config | `core/config.py`: typed `Settings`, env prefix `OPENMAYTAPI_`, `NoDecode` list parsing |
| Secrets | Env vars. Fernet envelope encryption helpers exist (`core/security.py`) |
| Deployment | `docker-compose.yml` (+ override), `deploy/compose/docker-compose.prod.yml`, `deploy/k8s/*` |
| Tests | pytest against real Postgres + pgvector, `FakeBridge`, fakeredis, mock LLM: 67 tests |

## 9. Reuse / modify / add

**Reuse unchanged:**
- `infra/llm`, `infra/embeddings`, `security.py`, `KnowledgeService`;
- RBAC catalog and `OrgScopedRepository`;
- all product services listed in §2;
- `AuditRepository`, `WebhookService.record_event`, Celery `run_async`;
- the dashboard Runs/Approvals pages.

**Modify (small, backward-compatible):**

| File | Change |
|---|---|
| `services/agent/runtime.py` | Extract the bounded loop (`execute`) so the employee agent reuses it; the customer agent keeps the same behaviour |
| `services/agent/tools/base.py`, `executor.py` | Add `required_permissions`, a `CRITICAL` risk tier, and actor fields on `ToolContext`; executor enforces permission codes |
| `services/agent/approvals.py` | Employee approvals re-check the requester's *current* permissions and run with the employee toolset |
| `domain/enums.py` | Add `ToolRisk.CRITICAL`, `ContactRole.EMPLOYEE`, `AgentRunSource.EMPLOYEE` |
| `models/agent.py` | Nullable `actor_user_id` / `employee_conversation_id` on `agent_run`, `agent_tool_call`, `agent_approval` |
| `core/config.py`, `main.py`, `workers/celery_app.py`, `workers/tasks/__init__.py`, `db/uow.py`, `api/v1/router.py` | Wiring |
| Frontend | Sidebar entry and an "AI Employee" page (settings, account linking) |

**Add:**

| Component | Path |
|---|---|
| Meta WhatsApp Cloud API adapter: signature, parser, client incl. interactive buttons and templates | `infra/whatsapp_cloud/` |
| Webhook gateway | `api/whatsapp_cloud.py`: `GET/POST /webhooks/whatsapp` |
| Employee bounded context | `services/employee/`: identity resolver + linking, inbound pipeline, orchestrator, tools wrapping existing services, commands |
| Tables | `employee_settings`, `employee_identity`, `employee_link_code`, `employee_inbound_event`, `employee_conversation`, `employee_message` |
| API | `api/v1/routes/employee.py`: settings, link codes, identities, conversations |
| Worker tasks | `workers/tasks/employee.py`, queue `employee` |
| Docs | `AI_EMPLOYEE_ARCHITECTURE.md`, `WHATSAPP_INTEGRATION.md`, `AGENT_TOOLS.md`, `SECURITY.md`, `APPROVALS.md`, `DEPLOYMENT.md` |

## 10. Risks

| Risk | Mitigation |
|---|---|
| Agent gains permissions the user lacks | Tools declare the *same* permission codes as the REST routes. The executor checks them on every call, and approvals re-check at execution time. No service account |
| Phone-number spoofing or hijack | Identity comes only from Meta-signed webhooks (`X-Hub-Signature-256`). Linking needs a one-time code generated by the logged-in user in the dashboard: hashed, 10-minute expiry, single use, attempts rate-limited. Users can revoke a link |
| Cross-tenant access | One identity → one (user, org). Every tool uses org-scoped repositories with the resolved org id |
| Ambiguous approvals ("yes", "ok") | Only an interactive **Approve** button press by the requesting user, or the exact `APPROVE <code>`. Free text never approves |
| Prompt injection via tool output or documents | Existing `<untrusted_*>` envelopes; permission and approval boundaries enforced in code |
| Meta 24-hour session window | Replies are within the window. Proactive messages (phase 7) need approved templates, and the adapter supports them |
| Slow agent runs block Meta | Webhook persists and enqueues, then returns 200; the agent runs in Celery |
| Cost runaway | Existing per-run cost/step caps plus per-org daily token limit (configurable per org) |
| Regressions in the customer-facing agent | Runtime refactor is behaviour-preserving and covered by the existing 34 agent tests |

## 11. Migration path

| Phase | Deliverable | Milestone |
|---|---|---|
| 0 | This audit | — |
| **1** | Cloud API adapter + webhook gateway, persisted/queued inbound events, identity resolution with account linking, employee conversation + transcript, basic agent reply | "Hello" from a linked number → "Hello! How can I help you?"; unlinked number → "I don't recognize this WhatsApp account…" |
| 2 | Read-only tools over existing services with permission checks | "What's the status of my devices / today's messages?" answered from real data |
| 3 | Write tools (low-risk execute; high/critical gated) | "Pause the Diwali bulk job", "replay failed webhooks" |
| 4 | Memory + RAG: reuse KnowledgeService; per-user long-term memory | "Remember our campaign window is 10 PM" |
| 5 | Approvals with WhatsApp interactive buttons; dashboard decisions; audit | "Send this offer to +91…" → [Approve] [Reject] |
| 6 | Multimodal: images (vision), PDFs (extract), voice (transcribe) | — |
| 7 | Proactive notifications via the existing `notification` table + templates, permission-aware and rate-limited | "Device *Sales Phone* disconnected" |
| 8 | Scheduled tasks (owner, schedule, permissions, next_run) on Celery beat | "Every morning at 9, send me yesterday's delivery stats" |
| 9 | Hardening | — |

**First implementation milestone (phase 1):**
- **Endpoints:** `GET/POST /webhooks/whatsapp` (verify token, signature, quick 200).
- **Inbound handling:** `employee_inbound_event` (unique per WhatsApp message id) → Celery `employee.handle_inbound`.
- **Identity:** resolve the number via `employee_identity`; unknown numbers get the "connect your account" reply, or are linked by `LINK <code>`.
- **Agent:** the linked user gets an agent reply through the shared loop.
- **Delivery:** replies sent via the Cloud API; delivery statuses tracked.
- **Tests:** mocked Graph API, no credentials needed.
