# Bridge Protocol

The control plane (Python/FastAPI) never speaks the WhatsApp wire protocol. Instead it talks to a **bridge**
service over this stable contract. The reference bridge is Node/Baileys (`bridge/`), but any implementation
that honors this contract — including a WhatsApp Cloud API adapter — can be dropped in.

Transport: internal HTTP for commands (control-plane → bridge), and an event channel (bridge → control-plane)
that is **either** a webhook `POST` back to the control plane **or** a publish onto the shared broker
(`connection.*`, `message.*` streams). Both directions authenticate with a shared bearer token
(`OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN`). In production put mTLS in front of both.

## Commands (control-plane → bridge)

| Method | Path | Body | Result |
|--------|------|------|--------|
| `POST` | `/sessions` | `{ device_id, org_id }` | Start a session; async `qr.updated` then `connection.update`. |
| `GET`  | `/sessions/{device_id}` | — | `{ status, phone, wa_jid, battery?, last_seen_at }` |
| `POST` | `/sessions/{device_id}/reconnect` | — | Force reconnect. |
| `POST` | `/sessions/{device_id}/logout` | — | Log the phone out (invalidates creds). |
| `DELETE` | `/sessions/{device_id}` | — | Tear down + wipe local creds. |
| `POST` | `/sessions/{device_id}/send` | `SendCommand` | `{ wa_message_id, status }` |
| `POST` | `/sessions/{device_id}/presence` | `{ to, state }` | typing/recording/paused |
| `POST` | `/sessions/{device_id}/read` | `{ chat_jid, message_ids[] }` | mark read |
| `GET`  | `/health` | — | `{ ok, sessions, uptime_s }` |

### `SendCommand`

```jsonc
{
  "client_ref": "uuid",                 // idempotency, echoed back on events
  "type": "text|image|video|audio|document|sticker|location|contact|poll|reaction",
  "to": "14155552671@s.whatsapp.net",   // or group jid ...@g.us
  "text": "hello",                       // text / caption
  "media": { "url": "https://...", "mime": "image/jpeg", "filename": "x.jpg" },
  "location": { "latitude": 0, "longitude": 0, "name": "", "address": "" },
  "poll": { "question": "?", "options": ["a","b"], "selectable_count": 1 },
  "reaction": { "message_id": "wa-id", "emoji": "👍" },
  "reply_to": "wa-message-id",
  "mentions": ["14155552671@s.whatsapp.net"]
}
```

Media is fetched by the bridge from a **control-plane signed URL** (`media.url`), so raw bytes never traverse
the command body. For inbound media the bridge uploads to object storage via a signed PUT the control plane
issues, then references the `storage_key` in the event.

## Events (bridge → control-plane)

Delivered to `POST {BRIDGE_CONTROL_PLANE_URL}/internal/bridge/events` (bearer auth) or published to the broker.
Envelope:

```jsonc
{
  "id": "evt_uuid",
  "type": "qr.updated|connection.update|message.received|message.status|presence.update|group.update|session.expired",
  "device_id": "uuid",
  "org_id": "uuid",
  "ts": "2026-07-22T10:00:00Z",
  "data": { /* type-specific */ }
}
```

| type | `data` |
|------|--------|
| `qr.updated` | `{ qr: "2@abc...", attempt: 1 }` |
| `connection.update` | `{ status: "connected|disconnected|banned", phone?, wa_jid?, reason? }` |
| `message.received` | normalized inbound message (`from`, `type`, `text`/`media`/`location`/…, `wa_message_id`, `timestamp`) |
| `message.status` | `{ client_ref?, wa_message_id, status: "sent|delivered|read|failed", error? }` |
| `presence.update` | `{ chat_jid, participant, presence }` |
| `group.update` | `{ group_jid, action, participants[] }` |
| `session.expired` | `{ reason }` |

## Session persistence & scaling

- The bridge persists Baileys auth state **encrypted at rest**; on restart it reconnects without a re-scan.
- Each device is pinned to a bridge node (`device.bridge_node`). The control plane routes commands to that
  node. A supervisor migrates sessions off a draining node (`session.migration`).
- Heartbeats: every device emits `connection.update` at an interval; the control plane marks a device
  `disconnected` if no heartbeat within the liveness window and fires `connection.update` webhooks.

## Idempotency & ordering

- `client_ref` makes sends idempotent end-to-end.
- Events carry a monotonic per-device sequence in `data._seq` (optional) so the control plane can detect gaps
  and request replay. Duplicate `evt_id`s are ignored (dedup set in Redis, TTL = replay window).
