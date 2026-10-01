from __future__ import annotations

import hashlib
import json
import secrets
from typing import Any


def stable_hash(payload: Any) -> str:
    """Deterministic SHA-256 of a JSON-serialisable value (tool-call dedupe, approval integrity)."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def approval_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous 0/O/1/I
    return "".join(secrets.choice(alphabet) for _ in range(6))


def truncate_json(data: Any, limit: int = 8_000) -> Any:
    raw = json.dumps(data, default=str)
    if len(raw) <= limit:
        return json.loads(raw)
    return {"truncated": True, "preview": raw[:limit]}


def mask_jid(jid: str | None) -> str | None:
    """``919812345678@s.whatsapp.net`` -> ``********5678`` for logs."""
    if not jid:
        return jid
    user = jid.split("@", 1)[0]
    return "*" * max(len(user) - 4, 0) + user[-4:]
