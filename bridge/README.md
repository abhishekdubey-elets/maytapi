# OpenMaytapi Bridge

The WhatsApp session engine for OpenMaytapi, built on [Baileys](https://github.com/WhiskeySockets/Baileys).
It is an **internal** service — only the control plane talks to it, over the contract in
[`../docs/BRIDGE_PROTOCOL.md`](../docs/BRIDGE_PROTOCOL.md).

## What it does

- Owns one WhatsApp multi-device WebSocket per connected device.
- Emits `qr.updated`, `connection.update`, `message.received`, `message.status` events back to the control
  plane (`POST /internal/bridge/events`), plus lightweight heartbeats.
- Accepts send commands (`text`, `image`, `video`, `audio`, `document`, `sticker`, `location`, `contact`,
  `poll`, `reaction`), presence, and read receipts.
- Persists Baileys auth state **encrypted at rest** (AES-256-GCM, keyed by `OPENMAYTAPI_ENCRYPTION_KEY`), so a
  restart reconnects without re-scanning the QR.
- Downloads inbound media and hands the bytes to the control plane (`POST /internal/bridge/media`) which
  stores them and returns a storage key.

## Run

```bash
npm install
BRIDGE_PORT=9100 \
BRIDGE_CONTROL_PLANE_URL=http://localhost:8000 \
OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN=dev-bridge-shared-secret-change-me \
OPENMAYTAPI_ENCRYPTION_KEY=<urlsafe-base64-32-bytes> \
npm start
```

Or via the root `docker-compose.yml` (`make up`), which wires it to the backend and Redis automatically.

## Endpoints (command side)

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/sessions` | Start a session (`{device_id, org_id}`) |
| `GET` | `/sessions/:id` | Status (`{status, phone, wa_jid, qr}`) |
| `POST` | `/sessions/:id/reconnect` | Force reconnect |
| `POST` | `/sessions/:id/logout` | Log the phone out |
| `DELETE` | `/sessions/:id` | Tear down + wipe creds |
| `POST` | `/sessions/:id/send` | Send a message |
| `POST` | `/sessions/:id/presence` | typing/recording/paused |
| `POST` | `/sessions/:id/read` | Mark messages read |
| `GET` | `/health` | `{ok, sessions, connected}` |

All non-health routes require `Authorization: Bearer $OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN`. Put mTLS in front
in production.

## Scaling

Sessions are stateful and pinned to a node. Run multiple bridge replicas and record each device's node
(`device.bridge_node`) in the control plane to route commands. Session state lives under `.sessions/` — mount
a persistent volume (or an encrypted object store) so restarts don't force re-scans.

> **Compliance:** WhatsApp Web automation may violate WhatsApp's Terms of Service. Use only with accounts you
> control or are authorized to operate; prefer the official Cloud API for regulated/high-volume use.
