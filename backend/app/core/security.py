"""Security primitives: password & API-key hashing, JWT, envelope encryption, TOTP, HMAC signatures.

Everything cryptographic lives here so it can be audited in one place. No business logic.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

# --- Password & API-key hashing (Argon2id) -----------------------------------------------------
# Tuned for interactive latency (~50-100ms) while remaining GPU-resistant.
_ph = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2, hash_len=32, salt_len=16)


def hash_password(password: str) -> str:
    """Return an Argon2id hash of ``password``."""
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Constant-time verify a password against its Argon2 hash."""
    try:
        return _ph.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError, Exception):  # noqa: BLE001
        return False


def needs_rehash(hashed: str) -> bool:
    """True if the stored hash uses outdated parameters and should be upgraded."""
    try:
        return _ph.check_needs_rehash(hashed)
    except InvalidHashError:
        return True


# --- API keys ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class GeneratedApiKey:
    """A freshly generated API key. ``secret`` is shown to the user exactly once."""

    secret: str  # full token given to the caller, e.g. om_live_<prefix>_<random>
    prefix: str  # short lookup prefix stored in the clear (indexed)
    key_hash: str  # argon2 hash of ``secret`` stored in the DB


def generate_api_key() -> GeneratedApiKey:
    """Generate a new API key: ``<config-prefix>_<8-char-prefix>_<43-char-secret>``."""
    lookup = secrets.token_hex(4)  # 8 chars, indexed for O(1) lookup
    body = secrets.token_urlsafe(32)
    secret = f"{settings.api_key_prefix}_{lookup}_{body}"
    return GeneratedApiKey(secret=secret, prefix=f"{settings.api_key_prefix}_{lookup}", key_hash=_ph.hash(secret))


def parse_api_key_prefix(secret: str) -> str | None:
    """Extract the indexed lookup prefix (e.g. ``om_live_abcd1234``) from a presented key.

    The secret is ``<config-prefix>_<lookup>_<body>``. The body is ``token_urlsafe`` and may itself contain
    ``_``, so we must take a *fixed* number of leading segments (config-prefix segments + the single lookup
    segment) rather than "everything but the last".
    """
    prefix_segments = len(settings.api_key_prefix.split("_")) + 1  # config prefix + lookup
    parts = secret.split("_")
    if len(parts) < prefix_segments + 1:
        return None
    return "_".join(parts[:prefix_segments])


def verify_api_key(secret: str, key_hash: str) -> bool:
    try:
        return _ph.verify(key_hash, secret)
    except Exception:  # noqa: BLE001
        return False


# --- Opaque tokens (email verify, password reset, invitations, refresh) --------------------------
def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """SHA-256 of an opaque token for at-rest storage (tokens are high-entropy so a fast hash is fine)."""
    return hashlib.sha256(token.encode()).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)


# --- JWT ----------------------------------------------------------------------------------------
TokenType = Literal["access", "refresh"]


def _now() -> datetime:
    return datetime.now(UTC)


def create_access_token(
    subject: str,
    *,
    org_id: str | None = None,
    scopes: list[str] | None = None,
    extra: dict[str, Any] | None = None,
    ttl_seconds: int | None = None,
) -> str:
    now = _now()
    ttl = ttl_seconds if ttl_seconds is not None else settings.access_token_ttl_seconds
    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if org_id:
        payload["org"] = org_id
    if scopes:
        payload["scopes"] = scopes
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_refresh_token_jwt(subject: str, jti: str, *, ttl_seconds: int | None = None) -> str:
    now = _now()
    ttl = ttl_seconds if ttl_seconds is not None else settings.refresh_token_ttl_seconds
    payload = {
        "sub": subject,
        "type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str, *, expected_type: TokenType | None = None) -> dict[str, Any]:
    """Decode and validate a JWT. Raises ``jwt.PyJWTError`` subclasses on failure."""
    payload = jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "iat", "sub"]},
    )
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"expected {expected_type} token, got {payload.get('type')}")
    return payload


def create_purpose_token(subject: str, purpose: str, *, ttl_seconds: int, extra: dict[str, Any] | None = None) -> str:
    """Signed, short-lived token for a single purpose (email verify, password reset, MFA challenge)."""
    now = _now()
    payload: dict[str, Any] = {
        "sub": subject,
        "type": "purpose",
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_purpose_token(token: str, purpose: str) -> dict[str, Any]:
    """Decode a purpose token and assert its ``purpose`` claim matches."""
    payload = jwt.decode(
        token, settings.secret_key, algorithms=[settings.jwt_algorithm], options={"require": ["exp", "sub"]}
    )
    if payload.get("type") != "purpose" or payload.get("purpose") != purpose:
        raise jwt.InvalidTokenError("invalid purpose token")
    return payload


# --- Envelope encryption (session creds, 2FA secrets) --------------------------------------------
def _fernet() -> Fernet:
    # Fernet key = urlsafe base64 of 32 bytes — exactly our encryption_key contract.
    return Fernet(base64.urlsafe_b64encode(settings.encryption_key_bytes))


def encrypt_bytes(plaintext: bytes) -> bytes:
    """Authenticated encryption (AES-128-CBC + HMAC via Fernet) of arbitrary bytes."""
    return _fernet().encrypt(plaintext)


def decrypt_bytes(ciphertext: bytes) -> bytes:
    try:
        return _fernet().decrypt(ciphertext)
    except InvalidToken as exc:
        raise ValueError("failed to decrypt payload") from exc


def encrypt_str(plaintext: str) -> str:
    return encrypt_bytes(plaintext.encode()).decode()


def decrypt_str(ciphertext: str) -> str:
    return decrypt_bytes(ciphertext.encode()).decode()


# --- TOTP (2FA) ---------------------------------------------------------------------------------
def generate_totp_secret() -> str:
    return pyotp.random_base32()


def totp_provisioning_uri(secret: str, account_name: str, issuer: str = "OpenMaytapi") -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=issuer)


def verify_totp(secret: str, code: str, valid_window: int = 1) -> bool:
    return pyotp.TOTP(secret).verify(code.strip().replace(" ", ""), valid_window=valid_window)


def generate_recovery_codes(count: int = 10) -> list[str]:
    return [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(count)]


# --- Webhook HMAC signatures --------------------------------------------------------------------
def sign_webhook(secret: str, body: bytes, *, timestamp: int | None = None) -> str:
    """Produce a Stripe-style signature header value: ``t=<unix>,v1=<hex>``."""
    ts = timestamp if timestamp is not None else int(time.time())
    signed_payload = f"{ts}.".encode() + body
    digest = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def verify_webhook_signature(secret: str, body: bytes, header: str, *, tolerance_seconds: int = 300) -> bool:
    """Verify a signature header produced by :func:`sign_webhook` within a replay window."""
    try:
        parts = dict(kv.split("=", 1) for kv in header.split(","))
        ts = int(parts["t"])
        provided = parts["v1"]
    except (ValueError, KeyError):
        return False
    if abs(int(time.time()) - ts) > tolerance_seconds:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)
