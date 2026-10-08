# Approvals

Both agents share one approval framework (`services/agent/approvals.py`, table `agent_approval`).

| Risk | Behaviour |
|---|---|
| `read_only` | Executes |
| `low_risk_write` | Executes. Needs approval when the org's approval policy is **strict** |
| `high_risk_write` | **Stops.** Creates an approval request (expires after `OPENMAYTAPI_AGENT_APPROVAL_TTL_MINUTES`) |
| `critical` | **Stops.** Same as high risk, with a 10-minute decision window |

## AI employee flow

1. The executor calls the tool's side-effect-free `preview()` and stores an `agent_approval` row:
   - `actor_user_id` and `employee_conversation_id`;
   - tool and arguments;
   - an `args_hash` over (tool, args);
   - a 6-character code;
   - `expires_at`.
   It also emits the `agent.approval_requested` webhook and audit entry.
2. The run ends with a **deterministic** message, not one written by the model: "⚠️ Approval needed — High risk/CRITICAL" + the preview + **[Approve] [Reject]** buttons (button ids `approve:<id>` / `reject:<id>`).
3. A decision is accepted only when it comes from:
   - an interactive button press from the **requesting user's linked number**;
   - that user replying exactly `APPROVE <code>` / `REJECT <code>`;
   - the dashboard (`POST /api/v1/agent/approvals/{id}/approve|reject`, permission `agent:approve`).

   Free text such as "yes" or "ok" is **never** treated as approval; it goes to the model, and the request stays pending.
4. Before executing, the approval service checks:
   - atomic compare-and-set `pending → approved` (no double execution, even on repeated button presses);
   - expiry;
   - argument-hash integrity;
   - the requester's membership is still active and they **still hold** the tool's `required_permissions`;
   - the tool is still enabled for the org.
5. It executes through the same executor (timeout, audit), with the requester's identity. It stores `status` (`executed`/`failed`), the `result` and `decided_by` (`user:<id>:whatsapp`, `user:<id>`, …), and replies with the outcome.

`/cancel` cancels the user's pending requests. Stale requests expire through the Celery beat task `agent.expire_approvals`.

## Stored fields

`id`, `organization_id`, `actor_user_id`, `tool_name`, `arguments`, `args_hash`, `summary`, `code`, `status`,
`created_at`, `expires_at`, `decided_at`, `decided_by`, `result`, plus links to the run and tool call.

## Sending messages: Send / Don't send

Tools that put a message in front of someone else (`SEND_TOOLS` in `services/employee/agent.py`, currently
`send_customer_message`) always stop for confirmation, and the prompt shows the **recipient and the exact text**:

- **Dashboard playground:** a confirmation card with a tick box ("I've checked the recipient and the message"). **Send**
  stays disabled until it's ticked; **Don't send** rejects it.
- **WhatsApp (Cloud API):** buttons **✅ Send** / **❌ Don't send**. **QR device channel:** typed `APPROVE <code>` /
  `REJECT <code>`.

Nothing is sent before confirmation; the approval expires otherwise.
