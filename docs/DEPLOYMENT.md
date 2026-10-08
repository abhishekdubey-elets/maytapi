# Deployment

## Services

| Service | Image / command | Notes |
|---|---|---|
| API | `backend` image, `uvicorn app.main:app` | Stateless; ≥ 2 replicas behind HTTPS |
| Worker | `celery -A app.workers.celery_app.celery worker -Q default,webhooks,bulk,media,usage,email,agent,employee` | Must include the `agent` and `employee` queues |
| Beat | `celery … beat` | **Exactly one** instance |
| Bridge | `bridge/` (Node, Baileys) | Tenant devices |
| Postgres 16 + pgvector | `deploy/postgres` (Alpine + pgvector), or managed Postgres with the `vector` extension | |
| Redis 7 | Managed or container | Broker, locks, rate limits, dedupe |
| Dashboard | `frontend` (Next.js) | |

## Release steps

1. Build images.
2. `alembic upgrade head`: baseline → AI agent (`8fe337fd96c0`) → AI employee (`a4ecd171efe9`). All additive.
3. Roll the API, worker, beat and dashboard.
4. `python -m app.scripts.seed` (idempotent): tops up system-role permissions such as `agent:*`.

## Environment (AI)

| Area | Variables |
|---|---|
| LLM | `OPENMAYTAPI_LLM_PROVIDER` (`openai`/`anthropic`), plus the matching key and model |
| Embeddings | `OPENMAYTAPI_EMBEDDING_PROVIDER=openai` + `OPENMAYTAPI_OPENAI_API_KEY`. Anthropic has no embeddings API |
| Guardrails | `OPENMAYTAPI_AGENT_*` (steps, tool calls, context tokens, execution seconds, cost per run, org daily tokens) |
| WhatsApp Cloud API | `OPENMAYTAPI_WHATSAPP_CLOUD_{ACCESS_TOKEN,PHONE_NUMBER_ID,VERIFY_TOKEN,APP_SECRET,DISPLAY_NUMBER}` (see WHATSAPP_INTEGRATION.md) |
| AI employee | `OPENMAYTAPI_EMPLOYEE_{LINK_CODE_TTL_MINUTES,LINK_ATTEMPTS_PER_HOUR,UNLINKED_REPLY_COOLDOWN_MINUTES,RATE_LIMIT_PER_MIN}` |

`OPENMAYTAPI_ENV=production` refuses mock LLM/embedding providers and private-network HTTP tools.

## Meta webhook

- **Callback:** `https://<api-host>/webhooks/whatsapp`. **HTTPS is required** by Meta.
- **Subscriptions:** subscribe the app to `messages`.
- **Routing:** if a proxy fronts the API, route `/webhooks/whatsapp` to the API **without** body rewriting, so the signature stays valid.

## Production checklist

- [ ] Real secrets in a secret manager. Generate `OPENMAYTAPI_SECRET_KEY` and `OPENMAYTAPI_ENCRYPTION_KEY` (32 bytes, urlsafe base64)
- [ ] `OPENMAYTAPI_ENV=production`; HTTPS everywhere; CORS limited to the dashboard origin
- [ ] Postgres with pgvector, backups and PITR; Redis on a private network with auth
- [ ] Worker consumes `agent,employee`; beat runs once
- [ ] Meta permanent System User token; app secret set; webhook verified; templates approved before proactive notifications
- [ ] Per-org AI employee settings reviewed (tools whitelist, approval policy, token limits)
- [ ] Alerts: failed `employee_inbound_event`, run error rate, `agent_llm_failed` (e.g. provider credit exhausted), daily cost
