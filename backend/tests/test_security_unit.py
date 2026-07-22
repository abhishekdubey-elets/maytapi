"""Unit tests for the security primitives (no DB / no app)."""

from __future__ import annotations

import time

from app.core import security
from app.core.utils import normalize_phone, qr_svg, slugify, to_whatsapp_jid


def test_password_hash_roundtrip() -> None:
    h = security.hash_password("correct horse battery staple")
    assert h != "correct horse battery staple"
    assert security.verify_password("correct horse battery staple", h)
    assert not security.verify_password("wrong", h)


def test_api_key_generation_and_verification() -> None:
    gen = security.generate_api_key()
    assert gen.secret.startswith("om_live_")
    assert security.parse_api_key_prefix(gen.secret) == gen.prefix
    assert security.verify_api_key(gen.secret, gen.key_hash)
    assert not security.verify_api_key("om_live_deadbeef_nope", gen.key_hash)


def test_jwt_access_roundtrip() -> None:
    token = security.create_access_token("user-1", org_id="org-1", scopes=["messages:send"])
    payload = security.decode_token(token, expected_type="access")
    assert payload["sub"] == "user-1"
    assert payload["org"] == "org-1"
    assert "messages:send" in payload["scopes"]


def test_purpose_token_type_enforced() -> None:
    token = security.create_purpose_token("user-1", "email_verify", ttl_seconds=60)
    payload = security.decode_purpose_token(token, "email_verify")
    assert payload["sub"] == "user-1"
    try:
        security.decode_purpose_token(token, "password_reset")
        raise AssertionError("should have rejected wrong purpose")
    except Exception:
        pass


def test_envelope_encryption_roundtrip() -> None:
    secret = "s3cr3t-session-creds"
    ct = security.encrypt_str(secret)
    assert ct != secret
    assert security.decrypt_str(ct) == secret


def test_totp_and_recovery_codes() -> None:
    import pyotp

    secret = security.generate_totp_secret()
    code = pyotp.TOTP(secret).now()
    assert security.verify_totp(secret, code)
    codes = security.generate_recovery_codes(5)
    assert len(codes) == 5 and len(set(codes)) == 5


def test_webhook_signature_roundtrip_and_replay_window() -> None:
    body = b'{"hello":"world"}'
    sig = security.sign_webhook("whsec_test", body)
    assert security.verify_webhook_signature("whsec_test", body, sig)
    assert not security.verify_webhook_signature("whsec_other", body, sig)
    old = security.sign_webhook("whsec_test", body, timestamp=int(time.time()) - 1000)
    assert not security.verify_webhook_signature("whsec_test", body, old, tolerance_seconds=300)


def test_phone_and_jid_helpers() -> None:
    assert normalize_phone("+1 202-456-1111") == "12024561111"
    assert to_whatsapp_jid("12024561111@s.whatsapp.net") == "12024561111@s.whatsapp.net"
    assert to_whatsapp_jid("120363000000000000@g.us").endswith("@g.us")
    assert slugify("My Cool Örg!") == "my-cool-org"


def test_qr_svg_is_browser_renderable() -> None:
    # Must be inline-HTML renderable: default SVG namespace, plain <rect> tags, no `svg:` prefix and no
    # XML declaration (the qrcode SvgImage factory produced all three, which browsers won't render).
    svg = qr_svg("2@some-whatsapp-qr-payload")
    assert svg.startswith("<svg ")
    assert 'xmlns="http://www.w3.org/2000/svg"' in svg
    assert "<svg:" not in svg
    assert "<?xml" not in svg
    assert svg.count("<rect") > 10
