# AI Employee — Tools

Tools are an **explicit whitelist** of thin adapters over existing services. Nothing is auto-exposed. Each tool
declares:

| Attribute | Meaning |
|---|---|
| `input_model` | Pydantic schema. Becomes the LLM tool schema and strictly validates model-produced arguments |
| `required_permissions` | The same RBAC codes the equivalent REST route requires |
| `risk_level` | `read_only`, `low_risk_write`, `high_risk_write` or `critical` |
| `preview()` | Side-effect-free dry run shown to the approver (high/critical) |
| `timeout_seconds` | Defaults to `OPENMAYTAPI_AGENT_TOOL_TIMEOUT_SECONDS` |

The audit policy is implicit:
- every call is stored in `agent_tool_call`;
- writes, denials and approvals are written to `audit_log` with `actor_user_id`.

## Execution path (per call)

```
model proposes call ─► tool exists & enabled for org ─► role == employee ─► required_permissions ⊆ user permissions
   ─► JSON/schema validation ─► risk gate (high/critical, or any write under "strict") ─► timeout ─► existing service
   ─► result (domain errors like "Cannot pause a completed job" surface verbatim; internals stay in logs) ─► audit
```

## Catalog

| Tool | Existing capability called | Permission | Risk |
|---|---|---|---|
| `knowledge_search`, `read_document` | `KnowledgeService` (existing RAG) | `agent:read` | read |
| `calculator`, `current_datetime` | built-in utilities | — | read |
| `list_devices` | `uow.devices.list_for_org` | `devices:read` | read |
| `messaging_overview` | `AnalyticsService.overview` | `analytics:read` | read |
| `usage_summary` | `AnalyticsService.usage` | `usage:read` | read |
| `search_messages` | `MessageRepository.paginate(search, direction, status, since, device, chat_kind, group)`; group names via the bridge, group sender shown; Status excluded | `messages:read` | read |
| `list_groups` | `BridgeClient.list_groups` per connected device (name, member count) | `messages:read` | read |
| `list_bulk_jobs` | `BulkService.list_jobs` | `bulk:read` | read |
| `webhook_health` | webhook endpoints + `paginate_for_org` deliveries | `webhooks:read` | read |
| `search_audit_log` | `AuditRepository.paginate` | `audit:read` | read |
| `billing_status` | `BillingService.get_subscription` | `billing:read` | read |
| `list_team` | `OrganizationService.list_members` | `members:read` | read |
| `customer_agent_overview` | agent runs + pending approvals | `agent:read` | read |
| `reconnect_device` | `DeviceService.reconnect` | `devices:write` | low |
| `pause_bulk_job` | `BulkService.pause` | `bulk:write` | low |
| `replay_webhook_deliveries` | `WebhookService.replay_delivery` (shared with the REST replay route) | `webhooks:write` | low |
| `resume_bulk_job` | `BulkService.resume` (sends messages) | `bulk:write` | **high** |
| `cancel_bulk_job` | `BulkService.cancel` | `bulk:write` | **high** |
| `send_customer_message` | `MessageService.send_text` (quota, idempotent `client_ref`) | `messages:send` | **high** |
| `decide_customer_agent_approval` | `ApprovalService.approve/reject` | `agent:approve` | **high** |
| `logout_device` | `DeviceService.logout` | `devices:write` | **critical** |

**Deliberately not exposed:**
- API-key creation/rotation (returns secrets);
- billing checkout and plan changes;
- member removal and role changes;
- org deletion;
- password and 2FA flows;
- device creation (needs a QR scan).

## Adding a tool

1. Find the existing service function (don't re-implement logic; move inline route logic into the service if needed, as was done for `WebhookService.replay_delivery`).
2. Subclass `EmployeeTool` in `services/employee/product_tools.py`. Set `input_model`, `required_permissions` (copy from the route), `risk_level`, and `preview()` for high/critical.
3. Append it to `PRODUCT_TOOLS`.
4. Add a test in `tests/test_employee.py`.

Admins can disable any tool per org (`employee_settings.allowed_tools`).
