# WhatsApp Integration

OpenMaytapi has **two independent WhatsApp integrations**:

| | Tenant devices | AI employee |
|---|---|---|
| Transport | Baileys bridge (WhatsApp Web multi-device), `bridge/` | **Meta WhatsApp Cloud API** (official) |
| Who chats | A tenant's customers ↔ the tenant's own numbers | Org staff ↔ one platform-wide AI employee number |
| Entry point | `/internal/bridge/events` | `GET/POST /webhooks/whatsapp` |
| Agent | Customer-facing agent (`docs/AI_AGENT.md`) | AI employee (`docs/AI_EMPLOYEE_ARCHITECTURE.md`) |

The rest of this document covers the Cloud API channel.

## Meta setup

1. developers.facebook.com → create a **Business** app → add **WhatsApp**.
2. Under **API Setup**, note the **Phone number ID**. A permanent token comes from a System User with `whatsapp_business_messaging`.
3. Under **App settings → Basic**, note the **App secret**.
4. Under **WhatsApp → Configuration → Webhook**, set the callback to `https://<api-host>/webhooks/whatsapp` and the verify token to `OPENMAYTAPI_WHATSAPP_CLOUD_VERIFY_TOKEN`. Then **subscribe to `messages`**.

| Variable | Meaning |
|---|---|
| `OPENMAYTAPI_WHATSAPP_CLOUD_ACCESS_TOKEN` | Graph API bearer token |
| `OPENMAYTAPI_WHATSAPP_CLOUD_PHONE_NUMBER_ID` | Sending number id; webhooks for other numbers are ignored |
| `OPENMAYTAPI_WHATSAPP_CLOUD_VERIFY_TOKEN` | Webhook handshake secret |
| `OPENMAYTAPI_WHATSAPP_CLOUD_APP_SECRET` | HMAC key for `X-Hub-Signature-256` |
| `OPENMAYTAPI_WHATSAPP_CLOUD_DISPLAY_NUMBER` | E.164 digits, used for the `wa.me` link shown when linking |
| `OPENMAYTAPI_WHATSAPP_CLOUD_API_VERSION` | Default `v25.0` |
| `OPENMAYTAPI_WHATSAPP_CLOUD_API_BASE_URL` | Default `https://graph.facebook.com`. Overridable for local stubs |

## Inbound

- **Signature:** `X-Hub-Signature-256: sha256=<hmac(app_secret, raw_body)>`, compared in constant time. Unsigned or invalid → `401` before parsing. Bodies over 1 MB → `413`.
- **Parsing:** `channels/whatsapp_cloud/parser.py` handles text, image, document (caption kept), interactive `button_reply`/`list_reply` (→ `button_id`), template quick-reply buttons and location. Audio, video, sticker and others are marked unsupported and get a polite reply. Reactions and system messages are ignored. Malformed items are skipped, never raised.
- **Delivery statuses** (`sent → delivered → read`, or `failed`) update `employee_message.delivery_status`; status never moves backwards.
- **Idempotency:** Redis `SETNX dedupe:employee:<channel>:<wamid>` (24 h) plus `UNIQUE(channel, external_id)` on `employee_inbound_event`. Authenticated payloads always get `200`, so Meta doesn't redeliver.

## Outbound (`WhatsAppCloudAdapter`)

| Method | Use |
|---|---|
| `send_text` | Splits at 4096 characters on paragraph, line or word boundaries |
| `send_buttons` | `type: interactive` reply buttons (≤ 3, title ≤ 20 chars, body ≤ 1024; longer context goes first as plain text). Used for **Approve / Reject** |
| `send_template` | Business-initiated messages outside the 24 h window (proactive notifications) |
| `mark_as_read(id, typing=True)` | Read receipt + typing indicator in one call |
| `download_media` | Two-step media fetch with a size cap |

**Retries:** only failures Meta definitely did not accept are retried (transport errors, 429, 5xx, throttling codes 4/80007/130429/131056…), with exponential backoff and jitter. A timed-out POST is **not** retried, because it may have been delivered.

## The 24-hour window

Replies to a user are within the customer-service window. Messages the business initiates later (phase 7 notifications) must use an approved **template**. An outside-window send fails with code 131047 and is recorded as `delivery_status=failed`.

## Account linking

Users never send passwords:
1. **Dashboard → AI Employee → Generate link code** (logged-in users only; API keys can't do this).
2. The user sends `LINK ABCD-2345` from their phone, or taps the `wa.me` link.
3. The worker matches the HMAC of the code (unused, under 10 minutes old, membership still active) and creates or relinks `employee_identity`.

Redemption attempts are rate-limited (`employee_link_attempts_per_hour`). Unlink via `/unlink` on WhatsApp or the dashboard.

## Local testing without Meta

Point `OPENMAYTAPI_WHATSAPP_CLOUD_API_BASE_URL` at a stub HTTP server that accepts `POST /v25.0/<phone_id>/messages`. Then POST signed webhooks to `/webhooks/whatsapp`. The test suite does the same with `respx` (`backend/tests/test_employee.py`).

## AI employee without a Meta account: QR-linked device channel

If you don't have a Meta developer account, the AI employee can use one of your **QR-linked devices** as its number.

1. **Devices → Add device** → scan the QR with a **spare** WhatsApp number. Don't use a personal number: every message to it goes to the AI employee.
2. **AI Employee → Organization settings → WhatsApp channel** → pick that device → **Save**.
3. Each team member: **Generate link code** → send `LINK ABCD-2345` to that device's number (the `wa.me` link points to it).

| | Cloud API channel | QR-linked device channel |
|---|---|---|
| Meta developer account | Required | Not needed |
| Approvals | Approve/Reject buttons (or typed code) | Typed `APPROVE <code>` / `REJECT <code>` |
| Replies | Graph API | Existing `MessageService` path (message log, quotas) |
| Read receipts / typing | Graph API | Bridge `mark_read` / presence `composing` |
| Status | Official, production-grade | **Unofficial** WhatsApp Web automation; the number can be banned |

Behaviour:
- **Exclusivity:** messages to the designated device are routed to the AI employee and **never** to the customer-facing agent.
- **Isolation:** identities are scoped to the device (`external_id = "<device_id>:<jid>"`), and link codes from another organization are rejected.
- **Unsupported messages:** group chats and broadcasts on that device are ignored. Non-text messages get a polite "please send text" reply.


## Mirror this WhatsApp (tenant devices)

By default only messages sent *through* OpenMaytapi (and received ones) are stored. With **Mirror this WhatsApp**
(`mirror_chats: true` on `POST /api/v1/devices`, or `PATCH /api/v1/devices/{id}` `{"sync_phone_messages": true}`, audited)
the device also stores:

- **Messages typed on the phone** (or WhatsApp Web/Desktop), private and group chats, as `outbound` with
  `payload.origin = "phone"`.
- **Chat history**: the recent history WhatsApp pushes to a newly linked device (`messaging-history.set`), imported as
  `payload.origin = "history"` with the original message time. WhatsApp only sends it **right after the QR scan**, so
  enable mirroring when adding the device (or turn it on, then log out and scan again).

Mirrored rows are not billed, fire no webhooks, and never trigger the customer agent or the AI employee. Media isn't
downloaded for them (type and caption only). WhatsApp Status is never stored. The AI employee's `search_messages`
can look back up to a year and shows chat names.
