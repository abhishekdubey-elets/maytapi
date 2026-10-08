"""Meta webhook signature validation (X-Hub-Signature-256).

Meta signs the *raw* request body with HMAC-SHA256 using the App Secret and sends
`sha256=<hexdigest>`. The raw bytes must be used - re-serialised JSON will not match.
"""

from __future__ import annotations

import hashlib
import hmac


def compute_signature(app_secret: str, raw_body: bytes) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()


def verify_meta_signature(app_secret: str, raw_body: bytes, header_value: str | None) -> bool:
    if not app_secret or not header_value:
        return False
    header_value = header_value.strip()
    if not header_value.startswith("sha256="):
        return False
    expected = compute_signature(app_secret, raw_body)
    return hmac.compare_digest(expected.encode(), header_value.encode())
