"""Small pure helpers shared across the app."""

from __future__ import annotations

import re
import secrets
import unicodedata

import phonenumbers
import qrcode


def qr_svg(data: str, *, box: int = 8, border: int = 2) -> str:
    """Render ``data`` as a clean, inline-renderable SVG QR code.

    Built by hand from the QR matrix so the output uses the default SVG namespace and plain ``<rect>``
    elements — NOT qrcode's ``SvgImage`` factory, which emits ``svg:``-prefixed tags + an XML declaration
    that a browser's HTML parser refuses to render when injected via ``dangerouslySetInnerHTML``.
    """
    qr = qrcode.QRCode(border=border, box_size=box, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    size = n * box
    rects = [
        f'<rect x="{x * box}" y="{y * box}" width="{box}" height="{box}"/>'
        for y, row in enumerate(matrix)
        for x, cell in enumerate(row)
        if cell
    ]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="{size}" height="{size}" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#ffffff"/>'
        f'<g fill="#000000">{"".join(rects)}</g></svg>'
    )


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
    """Resolve a recipient to a WhatsApp JID.

    Any value that is already a JID (contains ``@`` — individual ``@s.whatsapp.net``, group ``@g.us``, or the
    newer privacy ``@lid`` address) is passed through unchanged, so replies to a chat address work regardless
    of its form. A bare number is normalized to an individual JID.
    """
    value = value.strip()
    if "@" in value:
        return value
    return f"{normalize_phone(value)}@s.whatsapp.net"
