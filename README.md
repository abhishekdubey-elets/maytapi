# OpenMaytapi

> An open, self-hostable, enterprise-grade **WhatsApp API SaaS platform** — connect a WhatsApp account via QR, then send/receive messages, media, and webhook events over a clean REST API. A production-oriented alternative to Maytapi.

[![CI](https://github.com/openmaytapi/openmaytapi/actions/workflows/ci.yml/badge.svg)](https://github.com/openmaytapi/openmaytapi/actions)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)

---

## What this is

OpenMaytapi is a multi-tenant SaaS control plane plus a WhatsApp Web bridge. Customers sign up, create an
**Organization**, connect one or more **Devices** (WhatsApp phones) by scanning a QR code, and then drive
those devices through:

- A **REST API** (`/sendMessage`, `/sendImage`, `/sendPoll`, …) authenticated with per-org **API keys**.
- **Webhooks** for inbound messages, delivery/read receipts, presence, connection changes, and QR updates.
- A **dashboard** for QR login, device health, message logs, analytics, usage, billing, and team management.
- An **AI agent** that auto-replies on connected devices. It answers from the org's knowledge base, remembers
  each contact, calls tools (including the org's own APIs), hands off to humans, and asks the team to approve
  risky actions. OpenAI or Anthropic. See [`docs/AI_AGENT.md`](docs/AI_AGENT.md).
- An **AI employee** your team talks to on WhatsApp (official Cloud API). It acts with each person's own
  permissions over the platform's existing features (devices, messages, campaigns, webhooks, analytics, billing,
  team) and asks for button approval before risky actions. See
  [`docs/AI_EMPLOYEE_ARCHITECTURE.md`](docs/AI_EMPLOYEE_ARCHITECTURE.md).

## Architecture at a glance

OpenMaytapi is split into two planes that scale independently:

| Plane | Runtime | Responsibility |
|-------|---------|----------------|
| **Control plane** | Python 3.12 · FastAPI | Auth, orgs, RBAC, API keys, billing, webhooks, storage, public REST API, dashboard backend. |
| **WhatsApp bridge** | Node.js · [Baileys](https://github.com/WhiskeySockets/Baileys) | Owns the actual multi-device WhatsApp WebSocket sessions. Emits events; accepts send commands over an internal API. |
| **Workers** | Celery (Redis broker) | Webhook delivery + retries, bulk message jobs, usage rollups, media processing, email. |

> **Why a Node bridge?** WhatsApp Web multi-device is a moving target and the mature, browser-less client
> library (Baileys) is TypeScript. Rather than fight an immature Python port, the control plane speaks to a
> thin Node **bridge microservice** over an internal HTTP+WS contract. This keeps the SaaS logic in Python
> while the session engine stays on the best-supported library. The contract is documented in
> [`docs/BRIDGE_PROTOCOL.md`](docs/BRIDGE_PROTOCOL.md) so the bridge is swappable (Baileys today, WhatsApp
> Cloud API or a Go client tomorrow).

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full picture and
[`docs/DATABASE.md`](docs/DATABASE.md) for the ER diagram.

## Repository layout

```
openmaytapi/
├── backend/            # FastAPI control plane (Python 3.12, SQLAlchemy 2, Pydantic v2)
├── bridge/             # Node.js WhatsApp bridge (Baileys) — internal service
├── frontend/           # Next.js 14 dashboard (TypeScript, Tailwind, shadcn/ui)
├── sdks/               # Official client SDKs (python / js / go)
├── deploy/             # Docker, Kubernetes, Helm, Terraform, NGINX/Traefik
├── docs/               # Architecture, API spec, runbooks, ADRs
├── docker-compose.yml  # One-command local stack
└── Makefile            # Common developer tasks
```

## Quickstart (local, Docker)

```bash
cp .env.example .env            # fill in secrets (a dev-safe default set is provided)
make up                         # build + start postgres, redis, backend, bridge, worker, frontend
make migrate                    # apply database migrations
make seed                       # seed plans + a demo org/admin
```

Then open:

- Dashboard: <http://localhost:3000>
- API docs (Swagger): <http://localhost:8000/docs>
- API docs (ReDoc): <http://localhost:8000/redoc>
- Traefik dashboard: <http://localhost:8080>

Log in with the seeded admin (`admin@openmaytapi.com` / `ChangeMe!123`), open **Devices → Add device**, scan the
QR with WhatsApp on your phone, and send your first message:

```bash
curl -X POST http://localhost:8000/api/v1/messages/sendMessage \
  -H "Authorization: Bearer $OPENMAYTAPI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"device_id":"<device-uuid>","to":"14155552671","text":"Hello from OpenMaytapi 👋"}'
```

## Build status / roadmap

This repository is being built in phases. Current state is tracked in [`docs/STATUS.md`](docs/STATUS.md).

| Phase | Scope | State |
|-------|-------|-------|
| 1 | Architecture, ER diagram, folder structure, API spec | ✅ |
| 2 | Backend control plane (auth, orgs, RBAC, devices, messages, webhooks) | 🚧 in progress |
| 3 | Frontend dashboard | ⏳ |
| 4 | Worker system + WhatsApp bridge | ⏳ |
| 5 | Billing (Stripe) | ⏳ |
| 6 | Deployment (Docker/K8s/Helm/Terraform) | ⏳ |
| 7 | Documentation (OpenAPI, Postman, guides) | ⏳ |
| 8 | SDKs (Python / JS / Go) | ⏳ |
| 9 | Testing (unit / integration / load) | ⏳ |
| 10 | Production hardening | ⏳ |
| 11 | AI agent (LLM, tools, RAG, memory, approvals) | ✅ |
| 12 | AI employee over WhatsApp Cloud API (phases 1–3, 5) | ✅ — memory, multimodal, proactive, scheduling next |

## License

Apache-2.0. See [`LICENSE`](LICENSE).

> **Compliance note:** Automating WhatsApp via the Web multi-device protocol may violate WhatsApp's Terms of
> Service. OpenMaytapi is provided for self-hosting, education, and integration with accounts you control or
> are authorized to operate. For regulated/high-volume production use, prefer the official WhatsApp Business
> Cloud API — the bridge contract supports plugging it in. You are responsible for how you use this software.
