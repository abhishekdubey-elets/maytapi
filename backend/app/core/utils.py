"""Small pure helpers shared across the app."""

from __future__ import annotations

import re
import secrets
import unicodedata

import phonenumbers


def slugify(value: str, *, max_length: int = 60) -> str:
    """Turn arbitrary text into a URL-safe slug."""
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value[:max_length] or "org"


def unique_slug(base: str) -> str:
    """A slug with a short random suffix, for collision avoidance before a DB check."""
    return f"{slugify(base)}-{secrets.token_hex(3)}"


def normalize_phone(value: str, *, default_region: str | None = None) -> str:
    """Normalize a phone number / WhatsApp JID to a bare E.164 string (no ``+``).

    Accepts:
      * ``+14155552671`` / ``14155552671``
      * ``14155552671@s.whatsapp.net`` (individual JID)
      * ``120363...@g.us`` (group JID — returned unchanged)
    """
    value = value.strip()
    if value.endswith("@g.us"):
        return value  # group chats are addressed by JID, not a phone number
    if "@" in value:
        value = value.split("@", 1)[0]
    candidate = value if value.startswith("+") else f"+{value}"
    try:
        parsed = phonenumbers.parse(candidate, default_region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError(f"invalid phone number: {value}") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValueError(f"invalid phone number: {value}")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164).lstrip("+")


def to_whatsapp_jid(value: str) -> str:
    """Resolve a recipient to a WhatsApp JID."""
    value = value.strip()
    if value.endswith(("@g.us", "@s.whatsapp.net")):
        return value
    return f"{normalize_phone(value)}@s.whatsapp.net"
