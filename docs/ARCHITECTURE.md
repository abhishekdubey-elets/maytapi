# OpenMaytapi — Architecture

This document describes the system architecture, the runtime topology, request/event flows, and the key
design decisions (with rationale). It is the source of truth that every module in the repo must stay
consistent with.

## 1. Design goals

1. **Multi-tenant isolation** — one deployment serves many organizations; data and rate limits are scoped
   per-org and enforced at the query and middleware layers.
2. **Two independently-scalable planes** — the Python control plane (stateless, horizontally scalable) and
   the WhatsApp bridge (stateful, session-affinity) never share a process, so a crash in a WhatsApp session
   never takes down the API.
3. **Swappable session engine** — the bridge is defined by a protocol, not an implementation. Baileys today;
   WhatsApp Cloud API or another client tomorrow.
4. **Everything auditable** — every state-changing action writes an immutable audit record; every webhook
   delivery is logged with attempts and a dead-letter path.
5. **Clean architecture** — domain / application / infrastructure / presentation separation, repository
   pattern, unit-of-work, dependency injection. Business rules do not import FastAPI or SQLAlchemy.

## 2. Runtime topology

```mermaid
flowchart TB
    subgraph edge["Edge"]
        LB["Traefik / NGINX<br/>TLS · routing · rate-limit"]
    end

    subgraph cp["Control plane (stateless, N replicas)"]
        API["FastAPI app<br/>REST + WebSocket"]
        WS["Dashboard WS hub<br/>(realtime device/msg events)"]
    end

    subgraph workers["Workers (Celery)"]
        WHK["webhook-dispatch"]
        BULK["bulk-jobs"]
        MEDIA["media-processing"]
        USAGE["usage-rollup"]
        MAIL["email"]
    end

    subgraph bridge["WhatsApp bridge (stateful, session-affinity)"]
        B1["bridge-node #1<br/>Baileys sessions"]
        B2["bridge-node #2<br/>Baileys sessions"]
    end

    subgraph data["Stateful backing services"]
        PG[("PostgreSQL<br/>primary + replica")]
        RD[("Redis<br/>cache · locks · streams")]
        MQ[("Broker<br/>Redis Streams / RabbitMQ")]
        OBJ[("Object store<br/>S3 / R2 / MinIO")]
    end

    subgraph ext["External"]
        WA(("WhatsApp<br/>servers"))
        STRIPE(("Stripe"))
        SMTP(("SMTP / SES"))
    end

    Client["API clients / SDKs"] --> LB
    Browser["Dashboard (Next.js)"] --> LB
    LB --> API
    LB --> WS

    API <--> PG
    API <--> RD
    API --> MQ
    API <-->|internal HTTP+WS| B1
    API <-->|internal HTTP+WS| B2

    B1 <-->|Noise/WS| WA
    B2 <-->|Noise/WS| WA
    B1 -->|events| MQ
    B2 -->|events| MQ

    MQ --> WHK & BULK & MEDIA & USAGE & MAIL
    WHK -->|POST| CustWH["Customer webhook endpoints"]
    MEDIA <--> OBJ
    API <--> OBJ
    MAIL --> SMTP
    API <--> STRIPE
    WHK --> RD
    WS <--> RD
```

### Component responsibilities

- **Traefik/NGINX** — TLS termination, HTTP routing, global and per-key rate limiting, request-id injection.
- **FastAPI app** — all HTTP business logic: authentication, RBAC, org isolation, API-key auth, the public
  message API, webhook management, billing endpoints, and the dashboard's private API. Publishes send-commands
  to the bridge and enqueues background work.
- **Dashboard WS hub** — pushes live device status, QR frames, and inbound message previews to the browser.
  Fan-out state is kept in Redis pub/sub so any replica can serve any socket.
- **WhatsApp bridge** — holds the live WhatsApp sockets. Persists session credentials (encrypted) so a
  restart reconnects without re-scanning. Emits normalized events onto the broker; accepts send RPCs.
- **Workers** — asynchronous side effects: webhook delivery with retry/backoff/DLQ, bulk campaign fan-out,
  media download/transcode/thumbnail, usage aggregation, transactional email.
- **PostgreSQL** — system of record. Row-level org scoping enforced in the repository layer.
- **Redis** — response cache, distributed locks (session ownership, idempotency), rate-limit counters,
  dashboard pub/sub, and (optionally) the Streams broker.
- **Broker** — Redis Streams by default; RabbitMQ via the same `MessageBus` abstraction.
- **Object store** — media blobs. Pluggable S3 / Cloudflare R2 / MinIO behind one `Storage` interface.

## 3. Layered code architecture (control plane)

The backend follows a clean/hexagonal layout. Dependencies point inward only.

```mermaid
flowchart LR
    subgraph presentation["Presentation (app/api)"]
        R["Routers · deps · middleware"]
    end
    subgraph application["Application (app/services)"]
        S["Services · use-cases · Unit of Work"]
    end
    subgraph domain["Domain (app/domain)"]
        D["Entities · value objects · policies · events"]
    end
    subgraph infra["Infrastructure (app/infra, app/models, app/repositories)"]
        I["ORM models · repositories · bridge client · storage · cache · email · payments"]
    end

    R --> S --> D
    S --> I
    I -.implements ports.-> D
```

- **Domain** — pure Python. Business invariants (e.g. "a device belongs to exactly one org", "an API key's
  scopes gate each endpoint"), domain events, and enums. No framework imports.
- **Application/services** — orchestrate use-cases across repositories inside a Unit of Work; publish domain
  events; call infrastructure ports (bridge, storage, bus) through interfaces.
- **Infrastructure** — concrete adapters: SQLAlchemy repositories, the bridge HTTP client, storage drivers,
  cache, email senders, Stripe gateway.
- **Presentation** — FastAPI routers translate HTTP ⇄ application calls; thin, no business logic.

## 4. Key request flows

### 4.1 Connect a device (QR login)

```mermaid
sequenceDiagram
    participant U as Dashboard
    participant API as FastAPI
    participant BR as Bridge (Baileys)
    participant WA as WhatsApp
    U->>API: POST /devices  (name)
    API->>API: create Device(status=INITIALIZING)
    API->>BR: POST /sessions {device_id}
    BR->>WA: open socket
    WA-->>BR: QR string
    BR-->>API: event qr.updated {device_id, qr}
    API-->>U: WS device.qr {qr}
    U->>U: user scans QR with phone
    WA-->>BR: authenticated (creds)
    BR->>BR: persist encrypted creds
    BR-->>API: event connection.update {status=CONNECTED, phone}
    API->>API: Device.status=CONNECTED, store phone
    API-->>U: WS device.status {CONNECTED}
```

### 4.2 Send a message (public API)

```mermaid
sequenceDiagram
    participant C as Client (API key)
    participant API as FastAPI
    participant BR as Bridge
    participant WA as WhatsApp
    C->>API: POST /messages/sendMessage (device_id, to, text, Idempotency-Key)
    API->>API: authenticate api-key · check scope · rate-limit · quota
    API->>API: idempotency lookup (Redis)
    API->>API: persist Message(status=QUEUED)
    API->>BR: POST /sessions/{id}/send {to, text, client_ref}
    BR->>WA: relay message
    WA-->>BR: ack (server id)
    BR-->>API: event message.status {SENT, wa_message_id}
    API->>API: Message.status=SENT
    API-->>C: 202 {message_id, status}
    Note over API: later: DELIVERED / READ events update status<br/>and fire webhooks
```

### 4.3 Inbound message → webhook

```mermaid
sequenceDiagram
    participant WA as WhatsApp
    participant BR as Bridge
    participant BUS as Broker
    participant API as FastAPI (event ingest)
    participant W as webhook-dispatch worker
    participant CUST as Customer endpoint
    WA-->>BR: incoming message (+media ref)
    BR->>BUS: event message.received {device_id, payload}
    BUS->>API: consume · persist Message + Media(ref)
    API->>BUS: enqueue webhook.delivery(endpoint, event)
    BUS->>W: deliver
    W->>CUST: POST + X-OM-Signature (HMAC)
    alt 2xx
        CUST-->>W: 200
        W->>W: mark WebhookDelivery=DELIVERED
    else failure
        CUST-->>W: 5xx / timeout
        W->>W: schedule retry (exp backoff); after N → DLQ
    end
```

## 5. Multi-tenancy & isolation

- Every tenant-owned row carries `organization_id`. Repositories require an org scope; there is no unscoped
  "get by id" for tenant data.
- API keys belong to an org and carry **scopes** (`messages:send`, `devices:read`, …) and optional **IP
  allowlist** and **expiry**. Keys are stored only as a salted hash (`argon2`), with a short lookup prefix.
- Rate limits are enforced per API key and per org plan at the edge and re-checked in-app (token bucket in
  Redis).
- Object-store keys are namespaced `org/{org_id}/device/{device_id}/...` and served via signed URLs.

## 6. Security model

See [`docs/SECURITY.md`](SECURITY.md). Highlights: Argon2id password + API-key hashing, JWT access tokens
(short TTL) + rotating refresh tokens (revocable, stored hashed), optional TOTP 2FA, HMAC-SHA256 webhook
signatures with timestamp + replay window, envelope encryption for bridge session credentials and 2FA
secrets, strict input validation via Pydantic, parameterized queries only, CORS allowlist, CSRF protection
for cookie-based dashboard sessions, and a full audit log.

## 7. Observability

- **Structured logs** (JSON) with request-id / org-id / device-id correlation (`structlog`).
- **Metrics** (Prometheus) at `/metrics`: request latency histograms, queue depth, webhook success rate,
  active sessions, per-endpoint error rates.
- **Tracing** (OpenTelemetry → OTLP) across API → bridge → workers.
- **Errors** (Sentry) with release + org tagging.
- Dashboards and alert rules shipped in [`deploy/monitoring/`](../deploy/monitoring).

## 8. Technology decisions (ADR summary)

| Decision | Choice | Why |
|----------|--------|-----|
| API framework | FastAPI | Async, Pydantic-native, OpenAPI out of the box. |
| ORM | SQLAlchemy 2.0 (async) | Mature, typed, `asyncpg` driver. |
| Migrations | Alembic | Standard, autogenerate + hand-tuned. |
| Task queue | Celery on Redis | Battle-tested, rich retry/routing; `MessageBus` abstraction keeps RabbitMQ swappable. |
| Session engine | Baileys (Node) via bridge protocol | Best-supported browserless WhatsApp MD client; isolated from the API. |
| Frontend | Next.js 14 App Router | SSR + RSC, first-class TS, easy WS. |
| Object storage | S3 API (R2/MinIO compatible) | One interface, many backends. |
| Payments | Stripe | Subscriptions, metered usage, invoices, webhooks. |

Full ADRs live in [`docs/adr/`](adr/).
