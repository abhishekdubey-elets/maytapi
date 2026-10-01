# OpenMaytapi — API Specification

Base URL (self-hosted default): `https://api.your-domain.com/api/v1`

Two authentication schemes coexist:

| Audience | Scheme | Header |
|----------|--------|--------|
| **Programmatic** (SDKs, servers) | API key | `Authorization: Bearer om_live_xxx` |
| **Dashboard** (browser) | JWT access token (+ refresh) | `Authorization: Bearer <jwt>` |

All request/response bodies are JSON unless uploading multipart media. All timestamps are RFC 3339 UTC.
Errors follow a single envelope:

```json
{ "error": { "code": "rate_limited", "message": "Too many requests", "request_id": "req_abc", "details": {} } }
```

Common HTTP codes: `400` validation, `401` unauthenticated, `403` missing scope/permission, `404` not found
or cross-tenant, `409` conflict/idempotency, `422` semantic validation, `429` rate limit, `5xx` server.

## Conventions

- **Idempotency** — send `Idempotency-Key: <uuid>` on any `send*` call; a repeated key returns the original
  result instead of sending twice.
- **Pagination** — cursor based: `?limit=50&cursor=<opaque>`. Responses include `{ "data": [...], "next_cursor": "..." }`.
- **Rate limiting** — `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` headers; `429` on breach.
- **Phone numbers** — E.164 without `+` (e.g. `14155552671`) or a full WhatsApp JID (`14155552671@s.whatsapp.net`, `12036...@g.us` for groups).

---

## Authentication (dashboard)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/auth/register` | Create user + first org. |
| POST | `/auth/login` | Email/password → access+refresh (or `mfa_required`). |
| POST | `/auth/mfa/verify` | Complete login with a TOTP code. |
| POST | `/auth/refresh` | Rotate refresh token → new access token. |
| POST | `/auth/logout` | Revoke current refresh token. |
| POST | `/auth/verify-email` | Confirm email with a token. |
| POST | `/auth/password/forgot` | Start password reset. |
| POST | `/auth/password/reset` | Complete password reset. |
| GET  | `/auth/oauth/{provider}/start` | Begin Google/GitHub OAuth. |
| GET  | `/auth/oauth/{provider}/callback` | OAuth callback → tokens. |
| GET  | `/auth/me` | Current user + memberships. |

## Organizations, team & RBAC

| Method | Path | Permission |
|--------|------|-----------|
| GET/POST | `/orgs` | — / create |
| GET/PATCH/DELETE | `/orgs/{org_id}` | `org:read` / `org:write` |
| GET | `/orgs/{org_id}/members` | `members:read` |
| POST | `/orgs/{org_id}/invitations` | `members:invite` |
| POST | `/invitations/{token}/accept` | authenticated |
| PATCH/DELETE | `/orgs/{org_id}/members/{user_id}` | `members:write` |
| GET | `/orgs/{org_id}/roles` · POST custom role | `roles:read` / `roles:write` |

## Devices & sessions

| Method | Path | Description |
|--------|------|-------------|
| GET | `/devices` | List devices with live status. |
| POST | `/devices` | Create a device (starts a session, returns QR channel). |
| GET | `/devices/{id}` | Device detail + status + battery/meta. |
| GET | `/devices/{id}/qr` | Current QR (image/png or base64 JSON); long-polls until ready. |
| POST | `/devices/{id}/reconnect` | Force reconnect a dropped session. |
| POST | `/devices/{id}/logout` | Log the phone out (revoke WhatsApp session). |
| DELETE | `/devices/{id}` | Delete device + session. |
| GET | `/devices/{id}/status` | `{status, phone, last_seen_at}` (cheap poll). |
| WS | `/ws/devices` | Realtime device/QR/status stream (dashboard). |

## Messages (the core product API)

All accept `device_id` and a recipient (`to`); all are idempotent.

| Method | Path | Body highlights |
|--------|------|-----------------|
| POST | `/messages/sendMessage` | `to`, `text`, optional `reply_to`, `mentions[]` |
| POST | `/messages/sendImage` | `to`, `media` (url \| base64 \| media_id), `caption` |
| POST | `/messages/sendVideo` | `to`, `media`, `caption`, `gif_playback` |
| POST | `/messages/sendAudio` | `to`, `media`, `voice` (ptt) |
| POST | `/messages/sendDocument` | `to`, `media`, `filename` |
| POST | `/messages/sendSticker` | `to`, `media` (webp) |
| POST | `/messages/sendLocation` | `to`, `latitude`, `longitude`, `name`, `address` |
| POST | `/messages/sendContact` | `to`, `contacts[]` (vcard fields) |
| POST | `/messages/sendPoll` | `to`, `question`, `options[]`, `selectable_count` |
| POST | `/messages/sendReaction` | `to`, `message_id`, `emoji` (`""` to remove) |
| POST | `/messages/sendTyping` | `to`, `state` (`typing`\|`paused`\|`recording`) |
| POST | `/messages/markRead` | `message_id` or `chat_jid` |
| GET | `/messages` | Filters: `device_id`, `chat_jid`, `direction`, `type`, `status`, `since`, `until`, `q` (search), pagination. |
| GET | `/messages/{id}` | Single message + media links. |
| DELETE | `/messages/{id}` | Delete/revoke for everyone (`for_everyone=true`). |

**Example — send text**

```http
POST /api/v1/messages/sendMessage
Authorization: Bearer om_live_xxx
Idempotency-Key: 6f1c...-uuid
Content-Type: application/json

{ "device_id": "6f...", "to": "14155552671", "text": "Hello 👋" }
```

```json
202 Accepted
{ "message_id": "b3...", "wa_message_id": null, "status": "queued", "to": "14155552671@s.whatsapp.net" }
```

## Media

| Method | Path | Description |
|--------|------|-------------|
| POST | `/media` | Upload (multipart) → `{media_id, mime, size, sha256}`; reuse in send calls. |
| GET | `/media/{id}` | Metadata. |
| GET | `/media/{id}/download` | Signed redirect to the blob. |

Supported: images (jpg/png/webp), video (mp4), audio/voice (ogg/opus, mp3, m4a), documents (pdf, docx,
xlsx, zip, …), stickers (webp), GIF (as mp4 with `gif_playback`).

## Webhooks

| Method | Path | Description |
|--------|------|-------------|
| GET/POST | `/webhooks/endpoints` | List / create endpoint (`url`, `events[]`, `secret?`). |
| PATCH/DELETE | `/webhooks/endpoints/{id}` | Update / delete. |
| POST | `/webhooks/endpoints/{id}/test` | Send a signed `ping` event. |
| GET | `/webhooks/deliveries` | Delivery log (status, attempts, response). |
| POST | `/webhooks/deliveries/{id}/replay` | Replay a delivery. |

**Event types:** `message.received`, `message.sent`, `message.delivered`, `message.read`,
`message.reaction`, `presence.update`, `typing.update`, `media.received`, `group.update`,
`connection.update`, `qr.updated`, `session.expired`.

**Signature:** `X-OM-Signature: t=<unix>,v1=<hex hmac_sha256(secret, "<t>.<raw_body>")>`.
Verify within a 300s window to prevent replay.

**Envelope:**

```json
{
  "id": "evt_...", "type": "message.received", "created_at": "2026-07-22T10:00:00Z",
  "organization_id": "org_...", "device_id": "dev_...",
  "data": { "message": { "id": "...", "from": "...", "type": "text", "text": "hi" } }
}
```

## Bulk jobs

| Method | Path | Description |
|--------|------|-------------|
| POST | `/bulk/jobs` | Create from JSON list or uploaded CSV (`template`, `rate_per_min`). |
| GET | `/bulk/jobs` · `/bulk/jobs/{id}` | List / detail + progress counters. |
| POST | `/bulk/jobs/{id}/pause` · `/resume` · `/cancel` | Control. |
| GET | `/bulk/jobs/{id}/items` | Per-recipient results (paginated). |
| POST | `/bulk/validate-csv` | Validate a CSV before creating a job. |

## Analytics & usage

| Method | Path | Description |
|--------|------|-------------|
| GET | `/analytics/overview` | KPI tiles (messages today, active devices, error rate…). |
| GET | `/analytics/timeseries` | `metric`, `interval` (`day`/`hour`), `from`, `to`. |
| GET | `/usage` | Current-period usage vs plan limits. |

## API keys

| Method | Path | Description |
|--------|------|-------------|
| GET/POST | `/apikeys` | List / create (returns the secret **once**). |
| POST | `/apikeys/{id}/rotate` | Rotate secret. |
| PATCH | `/apikeys/{id}` | Scopes, IP allowlist, expiry, rate limit. |
| DELETE | `/apikeys/{id}` | Revoke. |
| GET | `/apikeys/{id}/usage` | Recent request log. |

## Billing

| Method | Path | Description |
|--------|------|-------------|
| GET | `/billing/plans` | Public plan catalog. |
| GET | `/billing/subscription` | Current subscription. |
| POST | `/billing/checkout` | Create Stripe Checkout session. |
| POST | `/billing/portal` | Stripe billing portal link. |
| GET | `/billing/invoices` | Invoice history. |
| POST | `/billing/webhook` | Stripe webhook receiver (signature-verified). |

## Admin (superadmin only)

`/admin/orgs`, `/admin/users`, `/admin/sessions`, `/admin/devices/{id}/force-logout`,
`/admin/analytics`, `/admin/health`.

## System

`GET /health` (liveness), `GET /health/ready` (readiness: db+redis+bridge), `GET /metrics` (Prometheus),
`GET /version`.

---

The machine-readable OpenAPI 3.1 document is served at `/openapi.json` and rendered at `/docs` (Swagger) and
`/redoc`. A Postman collection and Insomnia export are generated from it in [`docs/collections/`](collections/).


## AI agent

Endpoints under `/api/v1/agent` (permissions `agent:read` / `agent:write` / `agent:approve`; JWT or API key):
configuration, playground, contacts, conversations and execution timelines, runs, tools and org HTTP tools,
approvals, knowledge base, stats. See [`AI_AGENT.md`](AI_AGENT.md) for behaviour and Swagger (`/docs`, tag
**ai-agent**) for schemas. New webhook events: `agent.reply_sent`, `agent.handoff`, `agent.approval_requested`.
