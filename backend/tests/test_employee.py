"""AI employee (phase 1): Meta Cloud API webhook -> identity/linking -> agent -> reply via the Graph API (mocked).

No credentials needed: the Graph API is mocked with respx, the LLM is the deterministic mock provider.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import httpx
import pytest
import respx
from app.channels.whatsapp_cloud.adapter import set_whatsapp_cloud
from app.channels.whatsapp_cloud.signature import compute_signature
from app.core.config import settings
from app.infra.llm.factory import set_llm_override
from app.infra.llm.mock_provider import MockProvider
from app.services.agent import jobs

GRAPH = "https://graph.facebook.com/v25.0"
PHONE_ID = "PNID-TEST"
APP_SECRET = "cloud-app-secret"


# ------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def cloud(monkeypatch: pytest.MonkeyPatch) -> Any:
    for key, value in {
        "whatsapp_cloud_access_token": "cloud-token",
        "whatsapp_cloud_phone_number_id": PHONE_ID,
        "whatsapp_cloud_app_secret": APP_SECRET,
        "whatsapp_cloud_verify_token": "cloud-verify",
        "whatsapp_cloud_display_number": "15550001111",
        # Pin these too, so a developer's local .env (e.g. a stub base URL) can't leak into the tests.
        "whatsapp_cloud_api_base_url": "https://graph.facebook.com",
        "whatsapp_cloud_api_version": "v25.0",
    }.items():
        monkeypatch.setattr(settings, key, value)
    set_whatsapp_cloud(None)
    yield
    set_whatsapp_cloud(None)


@pytest.fixture
def graph() -> Any:
    """Mocked Graph API; every POST body to /messages is recorded in ``graph.sent``."""
    with respx.mock(assert_all_called=False) as router:
        sent: list[dict[str, Any]] = []

        def _messages(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            sent.append(body)
            if body.get("status") == "read":
                return httpx.Response(200, json={"success": True})
            out_id = f"wamid.OUT{uuid.uuid4().hex[:16]}"
            body["_id"] = out_id
            return httpx.Response(200, json={"messages": [{"id": out_id}]})

        router.post(f"{GRAPH}/{PHONE_ID}/messages").mock(side_effect=_messages)
        router.sent = sent  # type: ignore[attr-defined]
        yield router


@pytest.fixture
def queue() -> Any:
    captured: list[tuple[str, dict[str, Any]]] = []
    jobs.set_dispatcher(lambda job, kwargs: captured.append((job, kwargs)))

    async def drain() -> list[str]:
        from app.workers.tasks import employee as tasks

        out = []
        while captured:
            job, kwargs = captured.pop(0)
            if job == "employee.handle_inbound":
                out.append(await tasks._handle_inbound(kwargs["event_id"]))
            elif job == "employee.summarize_conversation":
                out.append(str(await tasks._summarize(kwargs["conversation_id"], kwargs.get("final", False))))
        return out

    class Q:
        jobs = captured

    Q.drain = staticmethod(drain)  # type: ignore[attr-defined]
    yield Q
    jobs.set_dispatcher(None)


@pytest.fixture
def llm() -> Any:
    provider = MockProvider()
    set_llm_override(provider)
    yield provider
    set_llm_override(None)


def new_number() -> str:
    return f"9199{uuid.uuid4().int % 10**8:08d}"


def payload(
    number: str,
    *,
    text: str | None = None,
    button: tuple[str, str] | None = None,
    msg_type: str = "text",
    msg_id: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "from": number,
        "id": msg_id or f"wamid.IN{uuid.uuid4().hex[:12]}",
        "timestamp": str(int(time.time())),
        "type": msg_type,
    }
    if text is not None:
        message["text"] = {"body": text}
    if button is not None:
        message["type"] = "interactive"
        message["interactive"] = {"type": "button_reply", "button_reply": {"id": button[0], "title": button[1]}}
    if msg_type == "audio":
        message["audio"] = {"id": "MEDIA1", "mime_type": "audio/ogg"}
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": PHONE_ID},
        "contacts": [{"profile": {"name": "Asha"}, "wa_id": number}],
        "messages": [message],
    }
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": value}]}],
    }


async def post(client: httpx.AsyncClient, body: dict[str, Any], *, secret: str = APP_SECRET) -> httpx.Response:
    raw = json.dumps(body).encode()
    return await client.post(
        "/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": compute_signature(secret, raw), "Content-Type": "application/json"},
    )


def texts_to(graph: Any, number: str) -> list[str]:
    out = []
    for b in graph.sent:
        if b.get("to") != number:
            continue
        if b.get("type") == "text":
            out.append(b["text"]["body"])
        elif b.get("type") == "interactive":
            out.append(b["interactive"]["body"]["text"])
    return out


async def link(client: httpx.AsyncClient, headers: dict[str, str], queue: Any, number: str) -> None:
    code = (await client.post("/api/v1/employee/link-codes", headers=headers)).json()["code"]
    await post(client, payload(number, text=f"LINK {code}"))
    assert await queue.drain() == ["linked"]


async def enable(client: httpx.AsyncClient, headers: dict[str, str], **extra: Any) -> None:
    resp = await client.put("/api/v1/employee/settings", headers=headers, json={"enabled": True, **extra})
    assert resp.status_code == 200, resp.text


# ------------------------------------------------------------------------------------------ webhook gateway
async def test_webhook_verification(client: httpx.AsyncClient) -> None:
    ok = await client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "cloud-verify", "hub.challenge": "987654"},
    )
    assert ok.status_code == 200 and ok.text == "987654"
    bad = await client.get(
        "/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}
    )
    assert bad.status_code == 403


async def test_signature_required_and_events_deduplicated(client: httpx.AsyncClient, queue: Any) -> None:
    body = payload(new_number(), text="hi", msg_id="wamid.DUP1")
    assert (await post(client, body, secret="wrong-secret")).status_code == 401
    first = await post(client, body)
    second = await post(client, body)  # Meta redelivery
    assert first.json()["accepted"] == 1 and second.json()["duplicates"] == 1
    assert [j for j, _ in queue.jobs] == ["employee.handle_inbound"]


# ------------------------------------------------------------------------------------------ identity
async def test_unlinked_number_is_told_to_connect_once(client: httpx.AsyncClient, queue: Any, graph: Any) -> None:
    number = new_number()
    await post(client, payload(number, text="what's broken?"))
    await post(client, payload(number, text="hello??"))
    assert await queue.drain() == ["ignored:unlinked", "ignored:unlinked"]
    replies = texts_to(graph, number)
    assert len(replies) == 1 and replies[0].startswith("I don't recognize this WhatsApp number")


async def test_link_code_flow_is_single_use_and_rate_limited(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any
) -> None:
    created = await client.post("/api/v1/employee/link-codes", headers=registered["headers"])
    assert created.status_code == 200
    body = created.json()
    assert body["whatsapp_link"].startswith("https://wa.me/15550001111?text=LINK%20")
    number = new_number()
    await post(client, payload(number, text=f"link {body['code'].lower()}"))
    assert await queue.drain() == ["linked"]
    assert texts_to(graph, number)[-1].startswith("✅ Linked!")
    mine = (await client.get("/api/v1/employee/identities/me", headers=registered["headers"])).json()
    assert len(mine) == 1 and mine[0]["number"].endswith(number[-4:]) and number not in json.dumps(mine)

    # The same code cannot be reused by another number.
    other = new_number()
    await post(client, payload(other, text=f"LINK {body['code']}"))
    assert await queue.drain() == ["ignored:link_failed"]
    assert "invalid or has expired" in texts_to(graph, other)[-1]
    # Brute force is throttled per number.
    for _ in range(settings.employee_link_attempts_per_hour):
        await post(client, payload(other, text="LINK ZZZZ-ZZZZ"))
    await queue.drain()
    assert "Too many linking attempts" in texts_to(graph, other)[-1]


async def test_api_keys_cannot_create_link_codes(client: httpx.AsyncClient, registered: dict) -> None:
    key = await client.post(
        "/api/v1/apikeys", headers=registered["headers"], json={"name": "k", "scopes": ["agent:read"]}
    )
    resp = await client.post("/api/v1/employee/link-codes", headers={"Authorization": f"Bearer {key.json()['secret']}"})
    assert resp.status_code in (401, 403)


# ------------------------------------------------------------------------------------------ phase 1 milestone
async def test_disabled_org_gets_notice(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any
) -> None:
    number = new_number()
    await link(client, registered["headers"], queue, number)
    await post(client, payload(number, text="Hello"))
    assert await queue.drain() == ["ignored:disabled"]
    assert "turned off" in texts_to(graph, number)[-1] and llm.calls == []


async def test_hello_round_trip(client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any) -> None:
    headers, number = registered["headers"], new_number()
    await link(client, headers, queue, number)
    await enable(client, headers)
    await post(client, payload(number, text="Hello", msg_id="wamid.HELLO1"))
    assert await queue.drain() == ["completed"]

    assert texts_to(graph, number)[-1] == "Hello! How can I help you?"
    read = next(b for b in graph.sent if b.get("status") == "read")
    assert read["message_id"] == "wamid.HELLO1" and read["typing_indicator"] == {"type": "text"}

    # The run is recorded against the acting user, visible in the existing runs API.
    runs = (await client.get("/api/v1/agent/runs", headers=headers)).json()["data"]
    run = next(r for r in runs if r["source"] == "employee")
    assert run["status"] == "completed" and run["total_tokens"] > 0
    convs = (await client.get("/api/v1/employee/conversations", headers=headers)).json()["data"]
    msgs = (await client.get(f"/api/v1/employee/conversations/{convs[0]['id']}/messages", headers=headers)).json()
    assert [(m["role"], m["delivery_status"]) for m in msgs] == [("user", "received"), ("assistant", "sent")]
    # The agent was told who it acts for, and with which tools.
    system = llm.calls[-1][0][0].content
    assert "You act on their behalf with exactly their permissions" in system and "knowledge_search" in system


async def test_commands_and_unsupported_media(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any
) -> None:
    headers, number = registered["headers"], new_number()
    await link(client, headers, queue, number)
    await enable(client, headers)
    await post(client, payload(number, text="/help"))
    await post(client, payload(number, text="/whoami"))
    await post(client, payload(number, msg_type="audio"))
    await post(client, payload(number, text="/unlink"))
    await post(client, payload(number, text="are you there?"))
    assert await queue.drain() == [
        "command:help",
        "command:whoami",
        "unsupported",
        "command:unlink",
        "ignored:unlinked",
    ]
    sent = texts_to(graph, number)
    assert "AI employee" in sent[-5] and "Test Org" in sent[-4] and "can't read audio" in sent[-3]
    assert sent[-2].startswith("This number is disconnected") and sent[-1].startswith("I don't recognize")


async def test_removed_membership_loses_access(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any
) -> None:
    from app.db.uow import UnitOfWork
    from app.domain.enums import MembershipStatus

    headers, number = registered["headers"], new_number()
    await link(client, headers, queue, number)
    await enable(client, headers)
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    async with UnitOfWork() as uow:
        membership = await uow.memberships.get_for_user_org(
            uuid.UUID(me["user"]["id"]), uuid.UUID(registered["org_id"])
        )
        membership.status = MembershipStatus.REVOKED
        await uow.commit()
    await post(client, payload(number, text="Hello"))
    assert await queue.drain() == ["ignored:no_membership"]
    assert "no longer active" in texts_to(graph, number)[-1] and llm.calls == []


async def test_redelivered_event_does_not_rerun_agent(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any
) -> None:
    headers, number = registered["headers"], new_number()
    await link(client, headers, queue, number)
    await enable(client, headers)
    await post(client, payload(number, text="Hello"))
    job = list(queue.jobs)
    await queue.drain()
    queue.jobs.extend(job)  # broker redelivery of the same event
    assert await queue.drain() == ["already_done"]
    assert len(llm.calls) == 1 and texts_to(graph, number).count("Hello! How can I help you?") == 1


async def test_delivery_statuses_update_transcript(
    client: httpx.AsyncClient, registered: dict, queue: Any, graph: Any, llm: Any
) -> None:
    headers, number = registered["headers"], new_number()
    await link(client, headers, queue, number)
    await enable(client, headers)
    await post(client, payload(number, text="Hello"))
    await queue.drain()
    out_id = graph.sent[-1]["_id"]
    status = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "W",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": PHONE_ID},
                            "statuses": [{"id": out_id, "status": "read", "timestamp": "1"}],
                        },
                    }
                ],
            }
        ],
    }
    await post(client, status)
    convs = (await client.get("/api/v1/employee/conversations", headers=headers)).json()["data"]
    msgs = (await client.get(f"/api/v1/employee/conversations/{convs[0]['id']}/messages", headers=headers)).json()
    assert msgs[-1]["delivery_status"] == "read"


# ============================================================================ phases 2, 3, 5: product tools
from app.infra.llm.base import LLMResponse, ToolCallRequest  # noqa: E402


def reply(text: str = "", *calls: ToolCallRequest) -> LLMResponse:
    return LLMResponse(text=text, tool_calls=list(calls), model="mock-model", provider="mock")


def call(name: str, cid: str = "c1", **args: Any) -> ToolCallRequest:
    return ToolCallRequest(id=cid, name=name, arguments=args)


async def set_role(org_id: str, me: dict, role: str) -> None:
    from app.db.uow import UnitOfWork

    async with UnitOfWork() as uow:
        membership = await uow.memberships.get_for_user_org(uuid.UUID(me["user"]["id"]), uuid.UUID(org_id))
        membership.role_id = (await uow.roles.get_system_role(role)).id
        await uow.commit()


@pytest.fixture
async def staff(client: httpx.AsyncClient, connected_device: dict, queue: Any, graph: Any, llm: Any) -> dict:
    """A linked, enabled AI employee user in an org that has one connected device."""
    number = new_number()
    await link(client, connected_device["headers"], queue, number)
    await enable(client, connected_device["headers"])
    me = (await client.get("/api/v1/auth/me", headers=connected_device["headers"])).json()
    return {**connected_device, "number": number, "me": me}


async def say(
    client: httpx.AsyncClient, queue: Any, number: str, text: str | None = None, button: tuple[str, str] | None = None
) -> list[str]:
    await post(client, payload(number, text=text, button=button))
    return await queue.drain()


async def tool_calls(client: httpx.AsyncClient, headers: dict, tool: str) -> list[dict]:
    return (await client.get(f"/api/v1/agent/tool-calls?tool={tool}", headers=headers)).json()["data"]


async def test_reads_real_product_data(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    llm.queue(reply("", call("list_devices")), reply("You have 1 device: Test Phone (connected)."))
    assert await say(client, queue, staff["number"], "how are my devices?") == ["completed"]
    observation = llm.calls[-1][0][-1]
    assert (
        observation.role == "tool" and "Test Phone" in observation.content and '"connected": 1' in observation.content
    )
    assert texts_to(graph, staff["number"])[-1] == "You have 1 device: Test Phone (connected)."
    calls = await tool_calls(client, staff["headers"], "list_devices")
    assert calls[0]["status"] == "succeeded"


async def test_multi_step_task_chains_tools(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    llm.queue(
        reply("", call("list_devices", "a")),
        reply("", call("reconnect_device", "b", device="Test Phone")),
        reply("Test Phone was flaky, so I asked the bridge to reconnect it."),
    )
    await say(client, queue, staff["number"], "check my devices and fix any that look stuck")
    assert len(llm.calls) == 3  # did not stop after the first tool call
    assert (await tool_calls(client, staff["headers"], "reconnect_device"))[0]["status"] == "succeeded"


async def test_agent_never_exceeds_user_permissions(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    await set_role(staff["org_id"], staff["me"], "viewer")  # viewers can read but not write bulk jobs
    llm.queue(reply("", call("pause_bulk_job", job="anything")), reply("You don't have permission to pause jobs."))
    await say(client, queue, staff["number"], "pause the campaign")
    denied = await tool_calls(client, staff["headers"], "pause_bulk_job")
    assert denied[0]["status"] == "denied" and "bulk:write" in denied[0]["error"]
    obs = llm.calls[-1][0][-1]
    assert obs.is_error and "bulk:write" in obs.content


async def test_domain_rules_from_existing_services_surface(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    from app.db.uow import UnitOfWork
    from app.domain.enums import BulkJobStatus
    from app.models.bulk import BulkJob

    async with UnitOfWork() as uow:
        uow.bulk_jobs.add(
            BulkJob(
                organization_id=uuid.UUID(staff["org_id"]),
                device_id=uuid.UUID(staff["device_id"]),
                name="Diwali Promo",
                status=BulkJobStatus.COMPLETED,
                total=10,
                processed=10,
            )
        )
        await uow.commit()
    llm.queue(reply("", call("pause_bulk_job", job="diwali")), reply("That campaign already finished."))
    await say(client, queue, staff["number"], "pause diwali")
    assert "Cannot pause a completed job" in llm.calls[-1][0][-1].content


async def test_high_risk_action_needs_button_approval(client, staff, queue, graph, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    customer = new_number()
    llm.queue(reply("", call("send_customer_message", to=customer, text="Your order #42 has shipped!")))
    assert await say(client, queue, staff["number"], f"tell {customer} their order shipped") == ["awaiting_approval"]
    prompt = next(b for b in reversed(graph.sent) if b.get("type") == "interactive")
    body = prompt["interactive"]["body"]["text"]
    assert "Send this WhatsApp message?" in body and customer in body and "Your order #42 has shipped!" in body
    buttons = prompt["interactive"]["action"]["buttons"]
    assert [b["reply"]["title"] for b in buttons] == ["✅ Send", "❌ Don't send"]
    approve_id = buttons[0]["reply"]["id"]
    assert approve_id.startswith("approve:") and not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)

    # Free text is never taken as approval: "yes" goes to the model, the request stays pending.
    llm.queue(reply("Please use the Approve button to confirm."))
    assert await say(client, queue, staff["number"], "yes") == ["completed"]
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)

    assert await say(client, queue, staff["number"], button=(approve_id, "Approve")) == ["approval:approve"]
    assert any(cmd.to.startswith(customer) and cmd.text == "Your order #42 has shipped!" for _, cmd in bridge.sent)
    assert texts_to(graph, staff["number"])[-1].startswith("✅ Done")
    # Replaying the same button press can never execute twice.
    await say(client, queue, staff["number"], button=(approve_id, "Approve"))
    assert "already executed" in texts_to(graph, staff["number"])[-1]
    assert sum(1 for _, cmd in bridge.sent if cmd.to.startswith(customer)) == 1
    audit = (await client.get("/api/v1/audit?action=agent.approval", headers=staff["headers"])).json()["data"]
    assert {"agent.approval.requested", "agent.approval.approved"} <= {a["action"] for a in audit}


async def test_reject_and_other_users_cannot_decide(client, staff, queue, graph, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    customer = new_number()
    llm.queue(reply("", call("send_customer_message", to=customer, text="hi")))
    await say(client, queue, staff["number"], "message them")
    prompt = next(b for b in reversed(graph.sent) if b.get("type") == "interactive")
    reject_id = prompt["interactive"]["action"]["buttons"][1]["reply"]["id"]
    approve_id = prompt["interactive"]["action"]["buttons"][0]["reply"]["id"]

    # Someone else's linked number (another org) presses this approval's button: not found for them.
    other = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"o-{uuid.uuid4().hex[:8]}@example.com",
            "password": "Sup3rSecret!",
            "full_name": "O",
            "organization_name": "Other Org",
        },
    )
    tok = other.json()["access_token"]
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})).json()
    other_headers = {"Authorization": f"Bearer {tok}", "X-Org-Id": me["memberships"][0]["organization_id"]}
    intruder = new_number()
    await link(client, other_headers, queue, intruder)
    await enable(client, other_headers)
    assert await say(client, queue, intruder, button=(approve_id, "Approve")) == ["approval:not_found"]

    assert await say(client, queue, staff["number"], button=(reject_id, "Reject")) == ["approval:reject"]
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)


async def test_permissions_rechecked_when_approving(client, staff, queue, graph, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    customer = new_number()
    llm.queue(reply("", call("send_customer_message", to=customer, text="promo")))
    await say(client, queue, staff["number"], "send promo")
    prompt = next(b for b in reversed(graph.sent) if b.get("type") == "interactive")
    approve_id = prompt["interactive"]["action"]["buttons"][0]["reply"]["id"]
    await set_role(staff["org_id"], staff["me"], "viewer")  # demoted before approving
    await say(client, queue, staff["number"], button=(approve_id, "Approve"))
    assert "no longer has permission" in texts_to(graph, staff["number"])[-1]
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)


async def test_critical_action_and_strict_policy(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    llm.queue(reply("", call("logout_device", device="Test Phone")))
    await say(client, queue, staff["number"], "log out the test phone")
    pending = (await client.get("/api/v1/agent/approvals?status=pending", headers=staff["headers"])).json()["data"]
    critical = next(a for a in pending if a["tool_name"] == "logout_device")
    assert (
        "CRITICAL"
        in next(b for b in reversed(graph.sent) if b.get("type") == "interactive")["interactive"]["body"]["text"]
    )
    from datetime import datetime

    window = datetime.fromisoformat(critical["expires_at"]) - datetime.fromisoformat(critical["created_at"])
    assert window.total_seconds() <= 11 * 60  # critical approvals expire fast

    await enable(client, staff["headers"], approval_policy="strict")
    llm.queue(reply("", call("reconnect_device", "s", device="Test Phone")))
    assert await say(client, queue, staff["number"], "reconnect it") == ["awaiting_approval"]


async def test_tools_are_tenant_isolated_and_admin_controls_apply(client, staff, queue, graph, llm) -> None:  # type: ignore[no-untyped-def]
    await enable(client, staff["headers"], allowed_tools=["list_devices", "messaging_overview"])
    llm.queue(reply("ok"))
    await say(client, queue, staff["number"], "what can you do?")
    offered = {s.name for s in llm.calls[-1][1]}
    assert offered == {"list_devices", "messaging_overview"}
    catalog = (await client.get("/api/v1/employee/tools", headers=staff["headers"])).json()
    assert {t["name"] for t in catalog if t["enabled"]} == {"list_devices", "messaging_overview"}
    assert next(t for t in catalog if t["name"] == "logout_device")["risk_level"] == "critical"
    bad = await client.put("/api/v1/employee/settings", headers=staff["headers"], json={"allowed_tools": ["rm_rf"]})
    assert bad.status_code == 422


# ====================================================================== QR-linked device channel (no Meta account)
from tests.conftest import BRIDGE_TOKEN  # noqa: E402


async def device_inbound(client: httpx.AsyncClient, device_id: str, jid: str, text: str) -> None:
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "message.received",
        "device_id": device_id,
        "data": {
            "wa_message_id": f"WA{uuid.uuid4().hex[:14]}",
            "from": jid,
            "chat_jid": jid,
            "type": "text",
            "text": text,
            "push_name": "Asha",
            "timestamp": int(time.time()),
        },
    }
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


def device_texts(bridge: Any, jid: str) -> list[str]:
    return [cmd.text or "" for _, cmd in bridge.sent if cmd.to == jid]


@pytest.fixture
async def device_employee(client: httpx.AsyncClient, connected_device: dict, queue: Any, llm: Any) -> dict:
    resp = await client.put(
        "/api/v1/employee/settings",
        headers=connected_device["headers"],
        json={"enabled": True, "bridge_device_id": connected_device["device_id"]},
    )
    assert resp.status_code == 200 and resp.json()["bridge_device_id"] == connected_device["device_id"]
    return connected_device


async def test_device_channel_link_hello_and_customer_agent_isolation(
    client, device_employee, queue, bridge, llm
) -> None:  # type: ignore[no-untyped-def]
    headers, device = device_employee["headers"], device_employee["device_id"]
    # Even with the customer-facing agent enabled, the AI employee device never reaches it.
    await client.put("/api/v1/agent/config", headers=headers, json={"enabled": True})
    status = (await client.get("/api/v1/employee/settings", headers=headers)).json()
    assert status["device"]["id"] == device and status["device"]["phone_number"] == "14155550000"

    jid = f"9198{uuid.uuid4().int % 10**8:08d}@s.whatsapp.net"
    await device_inbound(client, device, jid, "hi")
    assert [j for j, _ in queue.jobs] == ["employee.handle_inbound"]  # no customer-agent job
    assert await queue.drain() == ["ignored:unlinked"]
    assert device_texts(bridge, jid)[-1].startswith("I don't recognize this WhatsApp number")

    code = (await client.post("/api/v1/employee/link-codes", headers=headers)).json()
    assert code["whatsapp_link"].startswith("https://wa.me/14155550000?text=LINK")  # the device's own number
    await device_inbound(client, device, jid, f"LINK {code['code']}")
    assert await queue.drain() == ["linked"]
    await device_inbound(client, device, jid, "Hello")
    assert await queue.drain() == ["completed"]
    assert device_texts(bridge, jid)[-1] == "Hello! How can I help you?"
    assert (device, jid, "composing") in bridge.presence  # typing indicator through the bridge
    # The reply went through the platform's normal send path (message log / quotas).
    msgs = (await client.get("/api/v1/messages?direction=outbound&limit=50", headers=headers)).json()["data"]
    assert any(m["payload"].get("text") == "Hello! How can I help you?" for m in msgs)


async def test_device_channel_typed_approval(client, device_employee, queue, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device = device_employee["headers"], device_employee["device_id"]
    jid = f"9197{uuid.uuid4().int % 10**8:08d}@s.whatsapp.net"
    code = (await client.post("/api/v1/employee/link-codes", headers=headers)).json()["code"]
    await device_inbound(client, device, jid, f"LINK {code}")
    await queue.drain()
    customer = f"9196{uuid.uuid4().int % 10**8:08d}"
    llm.queue(reply("", call("send_customer_message", to=customer, text="Order shipped!")))
    await device_inbound(client, device, jid, f"tell {customer} the order shipped")
    assert await queue.drain() == ["awaiting_approval"]
    prompt = device_texts(bridge, jid)[-1]
    assert "Send this WhatsApp message?" in prompt and "APPROVE " in prompt
    approval_code = prompt.split("APPROVE ")[1][:6]
    await device_inbound(client, device, jid, "yes")  # never counts as approval
    llm.queue(reply("Please reply with the approval code."))
    await queue.drain()
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)
    await device_inbound(client, device, jid, f"APPROVE {approval_code}")
    assert await queue.drain() == ["approval:approve"]
    assert any(cmd.to.startswith(customer) and cmd.text == "Order shipped!" for _, cmd in bridge.sent)


async def test_device_channel_rejects_other_orgs_link_codes(client, device_employee, queue, bridge) -> None:  # type: ignore[no-untyped-def]
    other = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"x-{uuid.uuid4().hex[:8]}@example.com",
            "password": "Sup3rSecret!",
            "full_name": "X",
            "organization_name": "Elsewhere",
        },
    )
    tok = other.json()["access_token"]
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})).json()
    other_headers = {"Authorization": f"Bearer {tok}", "X-Org-Id": me["memberships"][0]["organization_id"]}
    foreign_code = (await client.post("/api/v1/employee/link-codes", headers=other_headers)).json()["code"]
    jid = f"9195{uuid.uuid4().int % 10**8:08d}@s.whatsapp.net"
    await device_inbound(client, device_employee["device_id"], jid, f"LINK {foreign_code}")
    assert await queue.drain() == ["ignored:link_failed"]
    assert "different organization" in device_texts(bridge, jid)[-1]
    # A device from another org can't be chosen as this org's AI employee device.
    bad = await client.put(
        "/api/v1/employee/settings",
        headers=other_headers,
        json={"enabled": True, "bridge_device_id": device_employee["device_id"]},
    )
    assert bad.status_code == 404


# ====================================================================== dashboard playground (no WhatsApp needed)
async def test_playground_chat_history_and_reset(client, registered, llm) -> None:  # type: ignore[no-untyped-def]
    headers = registered["headers"]
    out = await client.post("/api/v1/employee/playground", headers=headers, json={"message": "Hello"})
    assert out.status_code == 200, out.text
    assert out.json()["reply"] == "Hello! How can I help you?" and out.json()["approval"] is None
    history = (await client.get("/api/v1/employee/playground", headers=headers)).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    run = (await client.get(f"/api/v1/agent/runs/{out.json()['run_id']}", headers=headers)).json()
    assert run["source"] == "employee" and run["status"] == "completed"
    await client.post("/api/v1/employee/playground/reset", headers=headers)
    assert (await client.get("/api/v1/employee/playground", headers=headers)).json() == []


async def test_playground_uses_real_tools_and_permissions(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers = connected_device["headers"]
    llm.queue(reply("", call("list_devices")), reply("1 device: Test Phone."))
    out = (await client.post("/api/v1/employee/playground", headers=headers, json={"message": "my devices?"})).json()
    assert out["tools_used"] == ["list_devices"] and "Test Phone" in llm.calls[-1][0][-1].content
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    await set_role(connected_device["org_id"], me, "viewer")
    llm.queue(reply("", call("reconnect_device", device="Test Phone")), reply("You can't do that."))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "reconnect it"})
    assert "devices:write" in llm.calls[-1][0][-1].content  # denied by the user's own role


async def test_playground_approval_buttons(client, connected_device, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    headers = connected_device["headers"]
    customer = new_number()
    llm.queue(reply("", call("send_customer_message", to=customer, text="Hi from the team")))
    out = (await client.post("/api/v1/employee/playground", headers=headers, json={"message": "msg them"})).json()
    assert out["status"] == "awaiting_approval" and out["approval"]["risk"] == "high_risk_write"
    approval_id = out["approval"]["id"]
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)

    # Another organization's user cannot decide it.
    other = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"p-{uuid.uuid4().hex[:8]}@example.com",
            "password": "Sup3rSecret!",
            "full_name": "P",
            "organization_name": "Other",
        },
    )
    tok = other.json()["access_token"]
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})).json()
    other_headers = {"Authorization": f"Bearer {tok}", "X-Org-Id": me["memberships"][0]["organization_id"]}
    denied = await client.post(
        f"/api/v1/employee/approvals/{approval_id}/decide", headers=other_headers, json={"decision": "approve"}
    )
    assert denied.status_code == 403

    ok = await client.post(
        f"/api/v1/employee/approvals/{approval_id}/decide", headers=headers, json={"decision": "approve"}
    )
    assert ok.json()["ok"] and ok.json()["status"] == "executed"
    assert any(cmd.to.startswith(customer) and cmd.text == "Hi from the team" for _, cmd in bridge.sent)
    history = (await client.get("/api/v1/employee/playground", headers=headers)).json()
    assert history[-1]["content"].startswith("✅ Done")


async def test_playground_requires_a_dashboard_login(client, registered) -> None:  # type: ignore[no-untyped-def]
    key = await client.post(
        "/api/v1/apikeys", headers=registered["headers"], json={"name": "k", "scopes": ["agent:read"]}
    )
    resp = await client.post(
        "/api/v1/employee/playground",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {key.json()['secret']}"},
    )
    assert resp.status_code in (401, 403)


async def test_search_messages_is_readable_and_skips_status_stories(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    await device_inbound(client, device_id, "status@broadcast", "someone's story")
    await device_inbound(client, device_id, "919800000001@s.whatsapp.net", "")
    await device_inbound(client, device_id, "120363000000@g.us", "group hello")
    llm.queue(reply("", call("search_messages", direction="inbound")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "recent messages?"})
    observation = llm.calls[-1][0][-1].content
    assert "status@broadcast" not in observation and "someone's story" not in observation
    assert "+919800000001" in observation and "(no text - text message)" in observation
    assert "group chat" in observation and "@g.us" not in observation


async def phone_sent(client: httpx.AsyncClient, device_id: str, jid: str, text: str, wa_id: str | None = None) -> None:
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "message.sent_from_phone",
        "device_id": device_id,
        "data": {
            "wa_message_id": wa_id or f"WA{uuid.uuid4().hex[:14]}",
            "from": jid,
            "chat_jid": jid,
            "type": "text",
            "text": text,
            "timestamp": int(time.time()),
        },
    }
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


async def test_messages_sent_from_the_phone_sync_only_when_enabled(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    jid = "919800000002@s.whatsapp.net"
    await phone_sent(client, device_id, jid, "before opt-in")
    outbound = (await client.get("/api/v1/messages?direction=outbound", headers=headers)).json()["data"]
    assert outbound == []  # off by default: nothing stored

    resp = await client.patch(f"/api/v1/devices/{device_id}", headers=headers, json={"sync_phone_messages": True})
    assert resp.json()["meta"]["sync_phone_messages"] is True
    await phone_sent(client, device_id, jid, "see you at 5", wa_id="WAPHONE1")
    await phone_sent(client, device_id, jid, "see you at 5", wa_id="WAPHONE1")  # redelivery is deduped
    outbound = (await client.get("/api/v1/messages?direction=outbound", headers=headers)).json()["data"]
    assert len(outbound) == 1 and outbound[0]["status"] == "sent"

    llm.queue(reply("", call("search_messages", direction="outbound")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "last message I sent?"})
    observation = llm.calls[-1][0][-1].content
    assert "see you at 5" in observation and '"sent_via": "phone"' in observation.replace("'", '"')


async def test_playground_remembers_the_conversation(client, registered, llm) -> None:  # type: ignore[no-untyped-def]
    headers = registered["headers"]
    llm.queue(reply("Which device?"), reply("Looking at AI Employee."))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "show my last message on it"})
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "Device name is AI Employee"})
    sent = [(m.role, m.content) for m in llm.calls[-1][0] if m.role != "system"]
    assert sent == [
        ("user", "show my last message on it"),
        ("assistant", "Which device?"),
        ("user", "Device name is AI Employee"),
    ]


async def test_group_messages_are_searchable_by_group_name(client, connected_device, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    team, family = "120363000000001@g.us", "120363000000002@g.us"
    bridge.groups = [{"id": team, "subject": "Sales Team", "size": 12}, {"id": family, "subject": "Family", "size": 5}]
    await device_inbound(client, device_id, team, "target hit today")
    await device_inbound(client, device_id, family, "dinner at 8")
    await device_inbound(client, device_id, "919800000003@s.whatsapp.net", "private hello")

    llm.queue(reply("", call("list_groups")), reply("2 groups."))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "which groups am I in?"})
    observation = llm.calls[-1][0][-1].content
    assert "Sales Team" in observation and "Family" in observation and '"members": 12' in observation

    llm.queue(reply("", call("search_messages", group="sales")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "what's new in sales team?"})
    observation = llm.calls[-1][0][-1].content
    assert (
        "target hit today" in observation and "group: Sales Team" in observation and '"sender": "Asha"' in observation
    )
    assert "dinner at 8" not in observation and "private hello" not in observation

    llm.queue(reply("", call("search_messages", chat_type="private")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "private chats only"})
    observation = llm.calls[-1][0][-1].content
    assert "private hello" in observation and "target hit today" not in observation


async def test_group_messages_sent_from_the_phone_sync(client, connected_device) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    await client.patch(f"/api/v1/devices/{device_id}", headers=headers, json={"sync_phone_messages": True})
    await phone_sent(client, device_id, "120363000000001@g.us", "meeting moved to 4")
    outbound = (await client.get("/api/v1/messages?direction=outbound", headers=headers)).json()["data"]
    assert [m["chat_jid"] for m in outbound] == ["120363000000001@g.us"]


async def history_sync(client: httpx.AsyncClient, device_id: str, messages: list[dict]) -> None:
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "history.sync",
        "device_id": device_id,
        "data": {"messages": messages},
    }
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


async def test_mirrored_whatsapp_history_is_imported_and_answerable(client, connected_device, queue, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    ten_days_ago = int(time.time()) - 10 * 86400
    old = [
        {
            "wa_message_id": "H1",
            "chat_jid": "919800000004@s.whatsapp.net",
            "from": "919800000004@s.whatsapp.net",
            "type": "text",
            "text": "invoice sent?",
            "timestamp": ten_days_ago,
            "from_me": False,
            "chat_name": "Ravi",
        },
        {
            "wa_message_id": "H2",
            "chat_jid": "919800000004@s.whatsapp.net",
            "from": "919800000004@s.whatsapp.net",
            "type": "text",
            "text": "yes, sent this morning",
            "timestamp": ten_days_ago + 60,
            "from_me": True,
            "chat_name": "Ravi",
        },
    ]
    await history_sync(client, device_id, old)  # mirroring off: dropped
    assert (await client.get("/api/v1/messages", headers=headers)).json()["data"] == []

    await client.patch(f"/api/v1/devices/{device_id}", headers=headers, json={"sync_phone_messages": True})
    jobs_before = len(queue.jobs) if hasattr(queue, "jobs") else None
    await history_sync(client, device_id, old)
    await history_sync(client, device_id, old)  # re-sent batch is deduped
    rows = (await client.get("/api/v1/messages", headers=headers)).json()["data"]
    assert sorted(m["direction"] for m in rows) == ["inbound", "outbound"]
    assert all(m["created_at"].startswith(time.strftime("%Y-%m-%d", time.gmtime(ten_days_ago))) for m in rows)
    if jobs_before is not None:
        assert len(queue.jobs) == jobs_before  # history never triggers the customer agent or the AI employee

    llm.queue(reply("", call("search_messages", direction="outbound", since_hours=24 * 30)), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "last message I sent?"})
    observation = llm.calls[-1][0][-1].content
    assert "yes, sent this morning" in observation and "Ravi (+919800000004)" in observation
    assert '"sent_via": "history"' in observation


async def test_device_can_be_created_with_mirroring(client, registered) -> None:  # type: ignore[no-untyped-def]
    resp = await client.post(
        "/api/v1/devices", headers=registered["headers"], json={"name": "Mine", "mirror_chats": True}
    )
    assert resp.status_code == 201 and resp.json()["meta"] == {"sync_phone_messages": True}


async def test_chat_activity_counts_people_who_texted_today(client, connected_device, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    team = "120363000000009@g.us"
    bridge.groups = [{"id": team, "subject": "Sales Team", "size": 8}]
    for jid in ("919800000011@s.whatsapp.net", "919800000011@s.whatsapp.net", "919800000012@s.whatsapp.net", team):
        await device_inbound(client, device_id, jid, "hi")
    llm.queue(reply("", call("chat_activity", period="today", timezone="Asia/Kolkata")), reply("2 people."))
    await client.post(
        "/api/v1/employee/playground", headers=headers, json={"message": "how many persons texted me today"}
    )
    observation = llm.calls[-1][0][-1].content
    assert '"people_who_texted_privately": 2' in observation and '"group_chats_active": 1' in observation
    assert (
        '"messages_received": 4' in observation and "Asia/Kolkata" in observation and "group: Sales Team" in observation
    )


async def test_empty_model_answer_is_retried_not_rephrase(client, registered, llm) -> None:  # type: ignore[no-untyped-def]
    llm.queue(reply(""), reply("Here is the answer."))
    out = (
        await client.post("/api/v1/employee/playground", headers=registered["headers"], json={"message": "yes"})
    ).json()
    assert out["reply"] == "Here is the answer."


async def test_sending_needs_explicit_send_confirmation(client, connected_device, bridge, llm) -> None:  # type: ignore[no-untyped-def]
    headers = connected_device["headers"]
    customer = new_number()
    llm.queue(reply("", call("send_customer_message", to=customer, text="Your order ships today")))
    out = (await client.post("/api/v1/employee/playground", headers=headers, json={"message": "tell them"})).json()
    approval = out["approval"]
    assert approval["kind"] == "send_message"
    assert approval["details"]["to"] == f"+{customer}" and approval["details"]["text"] == "Your order ships today"
    assert "Send this WhatsApp message?" in out["reply"]
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)  # nothing goes out before Send
    no = await client.post(
        f"/api/v1/employee/approvals/{approval['id']}/decide", headers=headers, json={"decision": "reject"}
    )
    assert no.json()["status"] == "rejected"
    assert not any(cmd.to.startswith(customer) for _, cmd in bridge.sent)


def test_reasoning_models_get_headroom() -> None:
    from app.infra.llm.openai_provider import _is_reasoning_model

    assert _is_reasoning_model("gpt-5-mini") and _is_reasoning_model("o4-mini") and not _is_reasoning_model("gpt-4o")


async def inbound_from(client: httpx.AsyncClient, device_id: str, chat: str, text: str, name: str, participant=None):  # type: ignore[no-untyped-def]
    data = {
        "wa_message_id": f"WA{uuid.uuid4().hex[:14]}",
        "from": chat,
        "chat_jid": chat,
        "type": "text",
        "text": text,
        "push_name": name,
        "timestamp": int(time.time()),
    }
    if participant:
        data["participant"] = participant
    event = {"id": f"evt_{uuid.uuid4().hex}", "type": "message.received", "device_id": device_id, "data": data}
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


async def test_search_by_person_returns_only_their_messages(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    abhi, other, group = "919800000021@s.whatsapp.net", "919800000022@s.whatsapp.net", "120363000000021@g.us"
    await inbound_from(client, device_id, abhi, "msg-from-abhi-1", "Abhishek Rajdhar Dubey")
    await inbound_from(client, device_id, abhi, "msg-from-abhi-2", "Abhishek Rajdhar Dubey")
    await inbound_from(client, device_id, other, "msg-from-foundation", "Smartx Shakti Foundation")
    await inbound_from(client, device_id, group, "abhi-in-group", "Abhishek Rajdhar Dubey", participant=abhi)
    await inbound_from(client, device_id, group, "someone-else-in-group", "Ravi", participant=other)

    llm.queue(reply("", call("search_messages", person="Abhishek", direction="inbound", period="today")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "show me message of Abhishek"})
    observation = llm.calls[-1][0][-1].content
    for mine in ("msg-from-abhi-1", "msg-from-abhi-2", "abhi-in-group"):
        assert mine in observation
    for theirs in ("msg-from-foundation", "someone-else-in-group"):
        assert theirs not in observation
    assert "Abhishek Rajdhar Dubey (+919800000021)" in observation and "IST" in observation

    llm.queue(reply("", call("search_messages", person="Nobody Here")), reply("ok"))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "messages of Nobody Here"})
    assert "No contact matching" in llm.calls[-1][0][-1].content


async def test_send_resolves_recipient_by_name_and_never_trusts_a_guessed_number(
    client, connected_device, bridge, llm
) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    abhi = "919800000031@s.whatsapp.net"
    await inbound_from(client, device_id, abhi, "hello", "Abhishek Rajdhar Dubey")
    await inbound_from(client, device_id, "919800000032@s.whatsapp.net", "hi", "Abhishek Kumar")

    async def ask(*calls: Any, approval: bool = False) -> dict:
        # A run that stops for Send / Don't send doesn't make a second model call.
        llm.queue(reply("", *calls), *([] if approval else [reply("(model reply)")]))
        resp = await client.post("/api/v1/employee/playground", headers=headers, json={"message": "send it"})
        return resp.json()

    # By name: the number comes from the real chat, not from the model.
    out = await ask(call("send_customer_message", contact="Abhishek Rajdhar", text="meeting at 09 am"), approval=True)
    details = out["approval"]["details"]
    assert details["to"] == "+919800000031" and details["name"] == "Abhishek Rajdhar Dubey" and details["known"]
    assert "Abhishek Rajdhar Dubey (+919800000031)" in out["reply"]

    # A guessed number that isn't that contact's is refused - no approval is created.
    out = await ask(call("send_customer_message", contact="Abhishek Rajdhar", to="+919876543210", text="hi"))
    assert out["approval"] is None and "is not the number of 'Abhishek Rajdhar'" in llm.calls[-1][0][-1].content

    # Ambiguous and unknown names make it ask instead of guessing.
    out = await ask(call("send_customer_message", contact="Abhishek", text="hi"))
    assert out["approval"] is None and "Several contacts match" in llm.calls[-1][0][-1].content
    out = await ask(call("send_customer_message", contact="Priya", text="hi"))
    assert out["approval"] is None and "never guess" in llm.calls[-1][0][-1].content

    # A number the user typed, not in any chat, is allowed but flagged.
    out = await ask(call("send_customer_message", to="+919811112222", text="hi"), approval=True)
    assert out["approval"]["details"]["known"] is False and "not in your chats" in out["reply"]
    assert not any(cmd.text == "meeting at 09 am" for _, cmd in bridge.sent)


async def contacts_sync(client: httpx.AsyncClient, device_id: str, contacts: list[dict]) -> None:
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "contacts.sync",
        "device_id": device_id,
        "data": {"contacts": contacts},
    }
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


async def test_phone_contact_names_like_brother_are_understood(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers, device_id = connected_device["headers"], connected_device["device_id"]
    bro = "919800000041@s.whatsapp.net"
    brother = {"jid": bro, "phone": "919800000041", "saved_name": "Brother", "push_name": "Rohit"}
    await contacts_sync(client, device_id, [brother])  # mirroring off: not kept

    async def ask(*calls: Any, approval: bool = False) -> dict:
        llm.queue(reply("", *calls), *([] if approval else [reply("(model reply)")]))
        return (await client.post("/api/v1/employee/playground", headers=headers, json={"message": "q"})).json()

    out = await ask(call("send_customer_message", contact="Brother", text="call me"))
    assert (
        out["approval"] is None and "No WhatsApp chat or saved contact named 'Brother'" in llm.calls[-1][0][-1].content
    )

    await client.patch(f"/api/v1/devices/{device_id}", headers=headers, json={"sync_phone_messages": True})
    await contacts_sync(client, device_id, [brother])
    await contacts_sync(client, device_id, [{"jid": bro, "push_name": "Rohit S"}])  # no saved name: keeps "Brother"

    out = await ask(call("send_customer_message", contact="brother", text="call me"), approval=True)
    assert out["approval"]["details"]["to"] == "+919800000041" and out["approval"]["details"]["name"] == "Brother"

    await client.post(
        f"/api/v1/employee/approvals/{out['approval']['id']}/decide", headers=headers, json={"decision": "reject"}
    )
    await inbound_from(client, device_id, bro, "bro-says-hi", "Rohit S")
    await ask(call("search_messages", person="Brother", direction="inbound", period="today"))
    observation = llm.calls[-1][0][-1].content
    assert "bro-says-hi" in observation and "Brother (+919800000041)" in observation


async def test_save_contact_makes_a_name_sendable(client, connected_device, llm) -> None:  # type: ignore[no-untyped-def]
    headers = connected_device["headers"]
    save = ToolCallRequest(id="c1", name="save_contact", arguments={"name": "Brother", "phone": "+91 98000 00051"})
    llm.queue(reply("", save), reply("Saved."))
    await client.post("/api/v1/employee/playground", headers=headers, json={"message": "Brother is +919800000051"})
    assert '"name": "Brother", "phone": "+919800000051"' in llm.calls[-1][0][-1].content

    llm.queue(reply("", call("send_customer_message", contact="Brother", text="meeting at 09 am")))
    out = (await client.post("/api/v1/employee/playground", headers=headers, json={"message": "tell Brother"})).json()
    assert out["approval"]["details"]["to"] == "+919800000051" and out["approval"]["details"]["name"] == "Brother"


async def device_raw(client: httpx.AsyncClient, device_id: str, data: dict) -> None:
    data = {"wa_message_id": f"WA{uuid.uuid4().hex[:14]}", "type": "text", "timestamp": int(time.time()), **data}
    event = {"id": f"evt_{uuid.uuid4().hex}", "type": "message.received", "device_id": device_id, "data": data}
    resp = await client.post("/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    assert resp.status_code == 200, resp.text


async def test_add_number_invite_works_only_from_that_number(client, device_employee, queue, bridge) -> None:  # type: ignore[no-untyped-def]
    headers, device = device_employee["headers"], device_employee["device_id"]
    invited, stranger = "919800000061", "919800000062"
    inv = (await client.post("/api/v1/employee/link-codes", headers=headers, json={"phone": "+91 98000 00061"})).json()
    assert inv["phone"] == f"+{invited}" and "Only that number" in inv["instructions"]
    assert inv["share_link"].startswith(f"https://wa.me/{invited}?text=")
    pending = (await client.get("/api/v1/employee/invites", headers=headers)).json()
    assert [p["phone"] for p in pending] == [f"+{invited}"]

    # Someone else sending the code is refused, and the code isn't used up.
    s_jid = f"{stranger}@s.whatsapp.net"
    await device_raw(client, device, {"from": s_jid, "chat_jid": s_jid, "text": f"LINK {inv['code']}"})
    assert await queue.drain() == ["ignored:link_failed"]
    assert "issued for a different WhatsApp number" in device_texts(bridge, s_jid)[-1]

    # The invited person - even when WhatsApp addresses them by a privacy ID - can use it.
    lid = "123456789012345@lid"
    await device_raw(
        client,
        device,
        {"from": lid, "chat_jid": lid, "sender_pn": f"{invited}@s.whatsapp.net", "text": f"LINK {inv['code']}"},
    )
    assert await queue.drain() == ["linked"]
    assert (await client.get("/api/v1/employee/invites", headers=headers)).json() == []


async def test_invites_need_admin_for_others_and_can_be_revoked(client, device_employee, queue) -> None:  # type: ignore[no-untyped-def]
    headers, device = device_employee["headers"], device_employee["device_id"]
    other = await client.post(
        "/api/v1/employee/link-codes", headers=headers, json={"phone": "+919800000063", "user_id": str(uuid.uuid4())}
    )
    assert other.status_code == 404  # not a member of this org

    inv = (await client.post("/api/v1/employee/link-codes", headers=headers, json={"phone": "+919800000064"})).json()
    invite_id = (await client.get("/api/v1/employee/invites", headers=headers)).json()[0]["id"]
    assert (await client.delete(f"/api/v1/employee/invites/{invite_id}", headers=headers)).status_code == 200
    jid = "919800000064@s.whatsapp.net"
    await device_raw(client, device, {"from": jid, "chat_jid": jid, "text": f"LINK {inv['code']}"})
    assert await queue.drain() == ["ignored:link_failed"]  # revoked
