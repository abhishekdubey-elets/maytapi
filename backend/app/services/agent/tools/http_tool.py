"""Org-defined HTTP tools.

An org registers ``name / description / JSON schema / https URL / risk``. When the model calls it, the
platform POSTs ``{"tool", "arguments", "context"}`` to the URL, signed exactly like outbound webhooks
(``X-OM-Signature: t=<unix>,v1=<hmac>``), and hands the (size-capped) JSON response back to the model as
*untrusted* tool output.

SSRF defenses: https only, every resolved address must be public (no private/loopback/link-local/metadata/
reserved ranges), redirects are refused, response bodies are capped. Arguments are validated against the
org's JSON schema (subset validator below) before any request is made.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlsplit

import httpx
import orjson
from pydantic import BaseModel, ConfigDict

from app.core.config import settings
from app.core.security import sign_webhook
from app.domain.enums import ContactRole, ToolRisk
from app.models.agent import AgentHttpTool
from app.services.agent.tools.base import ApprovalPreview, Tool, ToolContext, ToolResult

MAX_RESPONSE_BYTES = 64_000
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_SCHEMA_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


class UnsafeUrlError(ValueError):
    pass


def check_url_shape(url: str) -> None:
    """Static URL checks (used at registration time and before every call)."""
    parts = urlsplit(url)
    allow_private = settings.agent_http_tools_allow_private_networks
    if parts.scheme != "https" and not (allow_private and parts.scheme == "http"):
        raise UnsafeUrlError("Tool URLs must use https")
    if not parts.hostname:
        raise UnsafeUrlError("Tool URL has no host")
    if parts.username or parts.password:
        raise UnsafeUrlError("Credentials in tool URLs are not allowed; use the signature header instead")


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or ip in ipaddress.ip_network("100.64.0.0/10")  # carrier-grade NAT
    )


async def assert_public_destination(url: str) -> None:
    check_url_shape(url)
    if settings.agent_http_tools_allow_private_networks:
        return
    host = urlsplit(url).hostname or ""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError("Tool host could not be resolved") from exc
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_is_public(a) for a in addresses):
        raise UnsafeUrlError("Tool URL resolves to a private or reserved network address")


def validate_against_schema(schema: dict[str, Any], value: dict[str, Any]) -> list[str]:
    """Validate the common JSON-schema subset (object, required, types, enum, lengths, bounds). Returns errors."""
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["arguments must be an object"]
    props: dict[str, Any] = schema.get("properties", {}) or {}
    for key in schema.get("required", []) or []:
        if key not in value:
            errors.append(f"{key}: required")
    if schema.get("additionalProperties") is False:
        errors += [f"{k}: unexpected property" for k in value if k not in props]
    for key, val in value.items():
        spec = props.get(key)
        if not spec:
            continue
        expected = _SCHEMA_TYPES.get(spec.get("type", ""))
        if expected and (not isinstance(val, expected) or (spec.get("type") != "boolean" and isinstance(val, bool))):
            errors.append(f"{key}: must be {spec['type']}")
            continue
        if "enum" in spec and val not in spec["enum"]:
            errors.append(f"{key}: must be one of {spec['enum']}")
        if isinstance(val, str):
            if "maxLength" in spec and len(val) > spec["maxLength"]:
                errors.append(f"{key}: longer than {spec['maxLength']}")
            if "minLength" in spec and len(val) < spec["minLength"]:
                errors.append(f"{key}: shorter than {spec['minLength']}")
        if isinstance(val, int | float) and not isinstance(val, bool):
            if "maximum" in spec and val > spec["maximum"]:
                errors.append(f"{key}: above {spec['maximum']}")
            if "minimum" in spec and val < spec["minimum"]:
                errors.append(f"{key}: below {spec['minimum']}")
    return errors


class _FreeformArgs(BaseModel):
    """Carries already-schema-validated arguments through the executor."""

    model_config = ConfigDict(extra="allow")


class HttpTool(Tool):
    """Adapter exposing an :class:`AgentHttpTool` row through the standard :class:`Tool` interface."""

    input_model = _FreeformArgs
    default_enabled = True

    def __init__(self, row: AgentHttpTool) -> None:
        self.row = row
        # Instance attributes shadow the ClassVars so each org tool reports its own identity.
        self.name = row.name  # type: ignore[misc]
        self.description = row.description  # type: ignore[misc]
        self.risk_level = ToolRisk(row.risk_level)  # type: ignore[misc]
        self.allowed_roles = frozenset(ContactRole(r) for r in row.allowed_roles)  # type: ignore[misc]
        self.timeout_seconds = float(row.timeout_seconds)  # type: ignore[misc]

    def input_schema(self) -> dict[str, Any]:
        schema = dict(self.row.input_schema or {})
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        return schema

    def validate(self, arguments: dict[str, Any]) -> BaseModel:
        errors = validate_against_schema(self.input_schema(), arguments)
        if errors:
            raise ValueError("; ".join(errors[:5]))
        return _FreeformArgs(**arguments)

    async def preview(self, args: BaseModel, ctx: ToolContext) -> ApprovalPreview:
        shown = orjson.dumps(args.model_dump()).decode()
        return ApprovalPreview(
            summary=f"Call {self.name} with {shown[:400]}", impact={"url_host": urlsplit(self.row.url).hostname}
        )

    async def execute(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        try:
            await assert_public_destination(self.row.url)
        except UnsafeUrlError as exc:
            return ToolResult(ok=False, error=f"The {self.name} integration is misconfigured ({exc}).")
        body = orjson.dumps(
            {
                "tool": self.name,
                "arguments": args.model_dump(),
                "context": {
                    "organization_id": str(ctx.org_id),
                    "device_id": str(ctx.device_id) if ctx.device_id else None,
                    "contact_jid": ctx.contact.jid if ctx.contact else None,
                    "conversation_id": str(ctx.conversation_id) if ctx.conversation_id else None,
                    "run_id": str(ctx.run_id) if ctx.run_id else None,
                },
            }
        )
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "OpenMaytapi-Agent/1.0",
            "X-OM-Signature": sign_webhook(self.row.secret, body),
            "X-OM-Tool": self.name,
        }
        async with (
            httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=False) as client,
            client.stream("POST", self.row.url, content=body, headers=headers) as resp,
        ):
            raw = b""
            async for chunk in resp.aiter_bytes():
                raw += chunk
                if len(raw) > MAX_RESPONSE_BYTES:
                    return ToolResult(ok=False, error=f"The {self.name} integration returned too much data.")
        if resp.is_redirect:
            return ToolResult(
                ok=False, error=f"The {self.name} integration tried to redirect; redirects are not followed."
            )
        if resp.status_code >= 400:
            return ToolResult(
                ok=False, error=f"The {self.name} integration is unavailable right now (HTTP {resp.status_code})."
            )
        try:
            data: Any = orjson.loads(raw) if raw else {}
        except orjson.JSONDecodeError:
            data = {"text": raw.decode("utf-8", errors="replace")[:4000]}
        return ToolResult(ok=True, data=data, summary=f"Called {self.name} (HTTP {resp.status_code})")
