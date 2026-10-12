# AI Agent

OpenMaytapi can answer WhatsApp messages on a connected device with an **AI agent** configured per organization
(and optionally per device). It is a real agent, not a canned auto-responder:
- it reasons over the conversation;
- it remembers each contact;
- it answers from the org's knowledge base;
- it calls tools, including the org's own APIs;
- it asks a human before risky actions.

WhatsApp stays a transport. The agent never talks to WhatsApp directly. It consumes platform `message` rows and
replies through `MessageService.send_text`, so quotas, usage metering, the message log, delivery statuses and
webhooks behave exactly as for any other outbound message.

## Flow

```mermaid
sequenceDiagram
    participant WA as WhatsApp
    participant BR as Bridge (Baileys)
    participant API as Control plane
    participant Q as Celery (queue: agent)
    participant AG as Agent runtime
    participant LLM as LLM (OpenAI / Anthropic)
    WA-->>BR: incoming message
    BR->>API: POST /internal/bridge/events (message.received)
    API->>API: persist Message, webhooks, realtime (one transaction)
    API->>Q: after commit, if the agent is enabled: agent.handle_inbound(message_id)
    Q->>AG: filters, contact, pause/takeover, rate limit, conversation
    AG->>BR: mark read + "typing…"
    AG->>AG: /commands (deterministic) or run the agent
    loop at most AGENT_MAX_STEPS
        AG->>LLM: context + tools
        LLM-->>AG: answer or tool calls
        AG->>AG: executor (role check, validation, approval gate, timeout, audit)
    end
    AG->>API: MessageService.send_text(client_ref = agent:<run_id>)
    API->>BR: send
    BR->>WA: reply
```

The agent never runs inside the bridge's HTTP request. Event ingest only enqueues, and it does so after commit.

## Who is on the other side

In OpenMaytapi the WhatsApp counterpart is usually the **org's customer**, not a staff member. Each chat has a role:

| Role | Who | Can |
|---|---|---|
| `customer` (default) | anyone messaging the device | chat, use customer-facing tools, trigger approval requests |
| `operator` | numbers listed in `operator_jids` | everything customers can, plus operator-only tools and **approving** requests in chat (`APPROVE <code>`) |

## Configuration (Dashboard → AI Agent, or `PUT /api/v1/agent/config`)

- **Org default** (`device_id` omitted) plus optional **per-device overrides** (`?device_id=`). An override replaces the default for that device.
- `enabled`: disabled by default. When disabled, event ingest does not even enqueue a job.
- `name`, `instructions`: the business persona, policies and product facts. These are placed in the system prompt **below** the platform security rules, so a tenant cannot relax them.
- `llm_provider` / `model`: per-tenant override of the platform default.
- `reply_in_groups` (off by default), plus `allowed_jids`, `blocked_jids` and `operator_jids` (bare numbers or JIDs).
- `enabled_tools`: `null` means all default tools; a list is an explicit allowlist and can include the org's HTTP tools.
- `auto_knowledge`: inject highly relevant knowledge passages automatically.
- `daily_token_limit`: per-org budget, overriding `OPENMAYTAPI_AGENT_ORG_DAILY_TOKEN_LIMIT`.

## Tools

| Tool | Risk | Roles | Notes |
|---|---|---|---|
| `knowledge_search`, `read_document` | read-only | all | org knowledge base (RAG) |
| `calculator`, `current_datetime` | read-only | all | safe AST evaluator, no `eval` |
| `contact_profile` | read-only | all | current contact only |
| `save_memory` | low-risk write | all | per-contact long-term memory |
| `request_human` | low-risk write | all | pauses the agent in that chat for 7 days and emits the `agent.handoff` webhook |
| `web_search` | read-only | all | only if Tavily is configured *and* listed in `enabled_tools` |
| `send_whatsapp_message` | **high-risk** | operator | message a third party from this device; always needs approval |
| **org HTTP tools** | configurable | configurable | see below |

### Org HTTP tools (your own APIs as agent tools)

`POST /api/v1/agent/http-tools` registers a name, description, JSON schema, `https` URL, risk level and allowed roles.
When the model calls the tool, the platform sends:

```http
POST <url>
Content-Type: application/json
X-OM-Tool: cancel_order
X-OM-Signature: t=1790000000,v1=<hex hmac-sha256 of "<t>.<body>" with the tool secret>

{"tool": "cancel_order", "arguments": {"order_id": "A-77"},
 "context": {"organization_id": "...", "device_id": "...", "contact_jid": "...", "conversation_id": "...", "run_id": "..."}}
```

- **Verifying the signature.** The secret is returned once, when the tool is created. Verify it exactly like OpenMaytapi webhooks (`verify_webhook_signature`).
- **Validating responses.** Your JSON response goes back to the model as *untrusted* data.
- **SSRF protection:**
  - https only, no credentials in the URL;
  - every resolved address must be public (private, loopback, link-local, CGNAT, metadata and reserved ranges are rejected);
  - redirects are refused;
  - responses are capped at 64 KB;
  - timeouts apply (≤ 30 s);
  - arguments are validated against your schema first.

## Human approval

A high-risk call never executes when the model asks for it. The executor:
1. does a dry-run `preview()` (e.g. "Send a WhatsApp message to +91… : '…'");
2. stores an `agent_approval` with the args hash, a 6-character code and an expiry;
3. emits the `agent.approval_requested` webhook.

The run then ends with a **deterministic** message:
- **Operators** get "Reply *APPROVE K7P2QX*".
- **Customers** get "I've passed your request to our team…".

Decisions happen only via:
- the dashboard or API (`POST /agent/approvals/{id}/approve|reject`, permission `agent:approve`);
- an operator replying `APPROVE <code>` / `/cancel <code>`. This is parsed before the LLM sees the message, and a customer typing it is just chatting.

Before executing, the approval service checks:
- **pending**, via an atomic compare-and-set, so it can never execute twice;
- **not expired**;
- **argument integrity**: the stored hash still matches;
- the **tool is still enabled**;
- the **requester's role is still allowed**.

The requesting customer is notified of the outcome on WhatsApp.

## Memory and context

- **Short-term:** the platform messages of the active conversation since the last summary, trimmed to the token budget, newest first.
- **Summary:** a rolling LLM summary, created when a conversation reaches `AGENT_SUMMARY_TRIGGER_MESSAGES`. It's included as *untrusted* context, never in the system prompt.
- **Long-term:** per-contact `agent_memory` rows in pgvector (facts, preferences, and an episode written when a conversation closes via `/reset` or inactivity).
- **Knowledge:** org documents (PDF, TXT, MD, DOCX) are chunked (recursive, with overlap), embedded by the worker, searched by HNSW cosine, then reranked (0.8 vector + 0.2 lexical, a threshold, dedupe, at most 3 chunks per document).

## Prompt-injection defense

| Source | Trust | Placement |
|---|---|---|
| Platform rules | trusted | system prompt, first |
| Tenant instructions | trusted (developer) | system prompt, below the security rules |
| Contact message | intent only | user turn |
| Tool output, documents, memories, summaries, web, attachments | **untrusted data** | `<untrusted_*>` envelopes, with forged closing tags neutralised and injection heuristics flagged |

The boundaries that hold even against a hijacked model:
- **Approvals** can't be granted by the model.
- **Role checks** live in the executor, not the prompt.
- **Arguments** are schema-validated.
- **Operator tools** are never offered to customers.
- **HTTP tools** are confined to public https endpoints.
- **Limits** cap steps, tool calls, time and cost.

## Operational behaviour

- **Idempotency.** `agent_run.trigger_message_id` is UNIQUE and a Redis lock guards processing. The reply text is saved before delivery, so a retried job re-sends it rather than calling the LLM again, and `client_ref=agent:<run_id>` makes the send itself idempotent.
- **Human takeover.** If a teammate sends a message in a chat through the platform (dashboard/API) within `AGENT_HUMAN_TAKEOVER_MINUTES`, the agent stays quiet in that chat. Messages typed directly on the phone are not visible to the platform (the bridge ignores the device's own messages).
- **Pause / block.** Pause or block a contact from the conversation page (`PATCH /agent/contacts/{id}`).
- **Rate limits and budgets:**
  - per-contact messages per minute;
  - per-org daily tokens;
  - per-run cost ceiling, steps, tool calls, per-tool cap, duplicate-call suppression and a wall-clock deadline.
- **Failures.** Tool failures are reported to the model as safe errors, with internals kept in logs. An LLM outage yields a polite fallback reply. If the device is disconnected, the run is recorded with `reply_not_delivered`.
- **Unsupported input.** Voice notes get a polite "please type" reply. Stickers, reactions, polls and similar are ignored.
- **Commands:** `/help`, `/reset`, `/memory`, `/memory clear` (everyone). `APPROVE <code>` and `/cancel [code]` are for operators only.

## Observability

Every run stores:
- provider and model;
- input and output tokens;
- estimated cost (configurable price table);
- latency and status;
- ordered **execution steps** ("Built context: 4 recent messages, 1 memory", "Used knowledge_search - Retrieved 3 passages");
- tool calls.

Private chain-of-thought is never stored or shown. `GET /agent/stats` aggregates runs, contacts, tokens, cost, errors, latency, per-model and per-tool usage, and a time series. New webhook events: `agent.reply_sent`, `agent.handoff`, `agent.approval_requested`.

## Setup

1. Use a Postgres with **pgvector**. `docker compose` builds `deploy/postgres` (postgres:16-alpine + pgvector). For managed Postgres, enable the `vector` extension.
2. `make migrate`. This adds the agent tables and HNSW indexes, and grants `agent:*` permissions to the system roles.
3. Set `OPENMAYTAPI_LLM_PROVIDER` and the matching API key, plus `OPENMAYTAPI_EMBEDDING_PROVIDER=openai` with an OpenAI key. Anthropic has no embeddings API, so embeddings use OpenAI. For keyless local trials use `mock` for both.
4. Restart the worker. It must consume the `agent` queue: `-Q default,webhooks,bulk,media,usage,email,agent`.
5. Dashboard → **AI Agent**: write the business instructions, upload a few documents, try the **Playground**, then switch **Enabled** on.

## Permissions

| Permission | Granted to |
|---|---|
| `agent:read` | all system roles |
| `agent:write` | owner, admin, developer |
| `agent:approve` | owner, admin |

API keys can carry `agent:read` / `agent:write`.

## API summary

All endpoints are under `/api/v1/agent`: `GET/PUT config`, `DELETE config/devices/{id}`, `POST playground`, `GET contacts`,
`PATCH contacts/{id}`, `GET conversations`, `GET conversations/{id}/timeline`, `GET runs`, `GET runs/{id}`,
`GET tools`, `GET tool-calls`, `POST/PATCH/DELETE http-tools`, `GET approvals`, `POST approvals/{id}/approve|reject`,
`POST/GET/DELETE knowledge/documents`, `POST knowledge/search`, `GET stats`. Full schemas are in Swagger (`/docs`) under the **ai-agent** tag.
