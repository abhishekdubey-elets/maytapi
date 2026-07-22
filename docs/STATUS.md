# Build Status

Living checklist of what is implemented in the repository right now. Updated as phases land.

Legend: ✅ done · 🚧 partial/in-progress · ⏳ not started

## Phase 1 — Architecture & spec
- ✅ System architecture (`docs/ARCHITECTURE.md`)
- ✅ Database ER diagram + data dictionary (`docs/DATABASE.md`)
- ✅ Public API specification (`docs/API.md`)
- ✅ Repository/folder structure
- ✅ Bridge protocol contract (`docs/BRIDGE_PROTOCOL.md`)

## Phase 2 — Backend control plane
- ✅ Project scaffolding (`pyproject.toml`, tooling, multi-stage `Dockerfile`)
- ✅ Settings/config with validation (`app/core/config.py`)
- ✅ Security primitives: Argon2id password + API-key hashing, JWT access/refresh, purpose tokens,
     Fernet envelope encryption, TOTP, HMAC webhook signatures (`app/core/security.py`) — **verified**
- ✅ Structured logging + correlation context (`app/core/logging.py`)
- ✅ Error model + exception handlers (`app/core/errors.py`)
- ✅ Async SQLAlchemy 2 engine + session + Base/mixins (`app/db`)
- ✅ Domain enums + RBAC permission catalog (`app/domain`) — **RBAC self-consistency verified**
- ✅ ORM models — all 24 entities (`app/models`)
- ✅ Repository pattern + Unit of Work (`app/repositories`, `app/db/uow.py`)
- ✅ Pydantic v2 schemas (common, auth, organization)
- ✅ Auth service: register→org+trial, login, 2FA (TOTP+recovery), rotating refresh, email verify,
     password reset (`app/services/auth_service.py`)
- ✅ RBAC + API-key dependencies (`app/api/deps.py`); bootstrap seed (`app/services/bootstrap.py`)
- ✅ App factory: request-id, CORS, trusted-host, gzip, security headers, Prometheus, Sentry (`app/main.py`)
- ✅ Alembic async env + seed + OpenAPI-export scripts
- ✅ All remaining repositories (devices, messages, webhooks, bulk, notifications) + keyset pagination
- ✅ Services: **device/session manager**, **message** (send*/idempotency/quota/media), **webhook** fan-out,
     **api-key**, **organization/members/invitations**, **event-ingest**
- ✅ Infra: **bridge client** (protocol command side), **storage** (S3/R2/MinIO + local), **email** (SMTP)
- ✅ Routers: health, auth, **organizations+invitations**, **api-keys**, **devices** (QR lifecycle),
     **messages** (all `send*` + list/get/delete), **media** (upload/download), **webhooks**,
     **realtime WS**, and the internal **bridge-events** ingest endpoint
- ✅ Unified auth: every product route accepts a dashboard **JWT or an API key** (`get_org_context`)
- ⏳ **Remaining in Phase 2:** bulk/analytics/usage/billing/admin routers + Alembic baseline migration
- ℹ️ Verified: full byte-compile + every `uow.<repo>` resolves + RBAC self-consistency. Live boot needs
     `pip install` + Postgres/Redis (via Docker).

## Phase 4 — Workers + bridge (started early — the webhook/bulk pipeline needs it)
- ✅ Celery app with per-queue routing + beat schedule (`app/workers/celery_app.py`)
- ✅ Tasks: **webhook delivery** (signed POST, exp-backoff, DLQ, auto-disable), **bulk** (rate-limited,
     pause/resume/cancel, self-continuation), **stale-device reaper**, **usage rollup**, **email queue**
- ⏳ The Node/Baileys **bridge service** implementation (`bridge/`) — protocol + Python client done, Node app pending

## Phase 3 — Frontend dashboard
- ⏳ Next.js app, auth flow, device QR, message console, analytics, billing

## Phase 5 — Billing
- ⏳ Stripe gateway, plans sync, checkout, portal, usage metering, invoice webhooks

## Phase 6 — Deployment
- ⏳ docker-compose (dev) ✅ / prod Dockerfiles / K8s manifests / Helm chart / Terraform / Traefik+NGINX

## Phase 7 — Documentation
- ✅ Architecture/DB/API markdown · ⏳ generated OpenAPI export, Postman/Insomnia, guides

## Phase 8 — SDKs
- ⏳ Python / JavaScript / Go clients + examples

## Phase 9 — Testing
- ⏳ pytest unit + integration, API tests, load tests, frontend tests, coverage gate

## Phase 10 — Production hardening
- ⏳ security headers, secrets manager, backups, autoscaling, chaos/runbooks
