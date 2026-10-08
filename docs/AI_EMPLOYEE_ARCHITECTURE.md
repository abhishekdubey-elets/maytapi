# AI Employee — Architecture

The AI employee is an orchestration layer over the existing product. **WhatsApp is the interface; OpenMaytapi's
existing services remain the execution platform.** Org staff message one official WhatsApp number. The agent acts
*as that user*, with that user's RBAC permissions, through thin tool adapters over existing services.

```
WhatsApp ─► Meta Cloud API ─► POST /webhooks/whatsapp ─► signature ─► dedupe + persist ─► Celery (queue: employee) ─► 200
                                                                                          │
   ┌──────────────────────────────────────────────────────────────────────────────────────┘
   ▼
 Identity resolution (employee_identity → user → membership → role permission codes)
   ▼
 Org controls (employee_settings: enabled, tools, model, limits, approval policy)
   ▼
 Deterministic layer: approval buttons / APPROVE <code>, /help /whoami /reset /unlink /cancel
   ▼
 Agent orchestrator (EmployeeAgent → shared AgentRuntime.execute: bounded loop)
   │   context: system rules + org notes + conversation summary + recent transcript (token-aware)
   ▼
 Tool registry (explicit whitelist) ─► executor: role ▸ required_permissions ▸ validation ▸ risk gate ▸ timeout ▸ audit
   ▼                                                                    │
 Existing services: DeviceService, MessageService, BulkService,         └─► high/critical → agent_approval + [Approve][Reject]
 AnalyticsService, WebhookService, BillingService, OrganizationService,
 ApprovalService, KnowledgeService (RAG) …
   ▼
 Reply → WhatsAppCloudAdapter.send_text / send_buttons → user
```

## Components

| Component | Path | Notes |
|---|---|---|
| Channel contract | `app/channels/base.py` | `InboundMessage`, `AgentMessage`, `ChannelAdapter`, `Button`. The agent core never sees Meta payloads |
| WhatsApp Cloud adapter | `app/channels/whatsapp_cloud/` | Signature, parser, Graph API client: text, interactive buttons, templates, read receipts + typing, media download |
| QR-device channel | `app/channels/bridge_device.py` | Alternative without a Meta account. A designated Baileys device (`employee_settings.bridge_device_id`); inbound captured in bridge event ingest, replies via `MessageService` |
| Webhook gateway | `app/api/whatsapp_cloud.py` | `GET/POST /webhooks/whatsapp` at the app root |
| Pipeline | `app/services/employee/inbound.py` | Accept (fast path) and process (worker); idempotent replay |
| Identity and linking | `app/services/employee/identity.py` | Resolver mirrors `api/deps.get_org_context`; one-time link codes |
| Orchestrator | `app/services/employee/agent.py` | Builds context, then the shared bounded loop (`services/agent/runtime.py::execute`) |
| Tools | `app/services/employee/tools.py`, `product_tools.py` | Whitelisted adapters over existing services (see AGENT_TOOLS.md) |
| Approvals | `app/services/agent/approvals.py` | Shared with the customer agent; the employee branch re-checks the requester's *current* permissions |
| Memory | `app/services/employee/memory.py` | Rolling conversation summaries (`employee.summarize_conversation`) |
| Worker tasks | `app/workers/tasks/employee.py` | `employee.handle_inbound`, `employee.summarize_conversation` |
| API | `app/api/v1/routes/employee.py` | Settings, link codes, identities, conversations, tool catalog, playground |
| Playground | `app/services/employee/playground.py`, `frontend/src/components/employee/playground.tsx` | Browser chat on /employee (channel `playground`). Dashboard login only; acts as the logged-in user with their permissions; real tool calls; inline Approve/Reject via `POST /employee/approvals/{id}/decide` (requester only) |
| Dashboard | `frontend/src/app/(dashboard)/employee/page.tsx` | Playground, settings, linking, tool whitelist. Runs and approvals reuse the AI Agent pages |

## Data model

| Table | Purpose |
|---|---|
| `employee_settings` | Per-org admin controls: enabled, notes, allowed tools, provider/model, daily tokens, approval policy, memory and notification toggles |
| `employee_identity` | WhatsApp number → (user, org). Unique per (channel, number). Status active/revoked |
| `employee_link_code` | HMAC-hashed one-time codes, 10-minute expiry, single use |
| `employee_inbound_event` | Idempotency anchor per WhatsApp message id; status and attempts |
| `employee_conversation` / `employee_message` | Staff ↔ AI transcript, summaries, delivery statuses |
| `agent_run`, `agent_step`, `agent_tool_call`, `agent_approval` | **Shared** with the customer agent; new nullable `actor_user_id` (+ `employee_conversation_id`) |

## Agent lifecycle (one inbound message)

1. **Webhook:** verify `X-Hub-Signature-256` → parse → Redis `SETNX` + UNIQUE insert → commit → enqueue → `200` (≈5–200 ms in local tests).
2. **Worker:** load the event (skip if already processed).
3. **Identity:**
   - `LINK <code>` → redeem;
   - unknown number → "I don't recognize this WhatsApp account…" (once per cooldown);
   - revoked membership or disabled user → refusal.
4. **Org settings:** disabled → notice. Then a per-user rate limit.
5. **Conversation:** inactivity rollover; persist the user message (an existing one triggers replay); read receipt + typing.
6. **Deterministic handling:** approval button / `APPROVE <code>` / commands.
7. **Agent loop:** up to `agent_max_steps`. The LLM proposes tool calls; the executor enforces permissions and risk; observations go back as untrusted data; multi-step chains continue until a final answer or a limit.
8. **High-risk or critical action:** the run stops with a deterministic approval prompt and **[Approve] [Reject]** buttons.
9. **Reply:** persisted *before* sending. Retryable send failures retry the job, and the replay path re-sends the stored reply.

## Observability

Each run stores:
- the acting user and org;
- provider, model, tokens and estimated cost;
- latency, status and errors;
- ordered safe steps ("Built context: 4 recent messages", "Used list_devices - Listed 3 device(s), 2 connected", "Model requested 1 tool call(s)").

Chain-of-thought is never stored. Provider errors are logged with their reason, for example `credit balance is too low`; users get a polite fallback.

## Phases

| Phase | State |
|---|---|
| 0 audit | ✅ |
| 1 connectivity | ✅ |
| 2 read tools | ✅ |
| 3 write tools | ✅ |
| 5 approvals | ✅ |
| 4 memory/RAG | partial: RAG reused via `knowledge_search`; conversation summaries ✅; per-user long-term memory next |
| 6 multimodal | next. Adapter `download_media` is in place; images/documents are accepted by the parser |
| 7 proactive notifications | next. Plan: existing `notification` table with `channel="whatsapp"` + Cloud API templates, permission-aware and rate-limited |
| 8 scheduled tasks | next |
| 9 hardening | next |
