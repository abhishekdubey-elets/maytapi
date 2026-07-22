"""Two-factor authentication (TOTP) flow test."""

from __future__ import annotations

import httpx
import pyotp


async def test_full_mfa_enrolment_and_login(client: httpx.AsyncClient, registered: dict) -> None:
    headers = {"Authorization": f"Bearer {registered['access']}"}

    # 1) Begin enrolment -> secret.
    setup = await client.post("/api/v1/auth/mfa/setup", headers=headers)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    assert setup.json()["qr_svg"].startswith("<")

    # 2) Enable with a valid TOTP code.
    code = pyotp.TOTP(secret).now()
    enable = await client.post("/api/v1/auth/mfa/enable", json={"mfa_token": "", "code": code}, headers=headers)
    assert enable.status_code == 200, enable.text

    # 3) Login now returns an MFA challenge instead of tokens.
    login = await client.post(
        "/api/v1/auth/login", json={"email": registered["email"], "password": "Sup3rSecret!"}
    )
    assert login.status_code == 200
    assert login.json().get("mfa_required") is True
    mfa_token = login.json()["mfa_token"]

    # 4) Complete login with a fresh code.
    verify = await client.post(
        "/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": pyotp.TOTP(secret).now()}
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["access_token"]


async def test_mfa_verify_rejects_bad_code(client: httpx.AsyncClient, registered: dict) -> None:
    headers = {"Authorization": f"Bearer {registered['access']}"}
    setup = await client.post("/api/v1/auth/mfa/setup", headers=headers)
    secret = setup.json()["secret"]
    await client.post(
        "/api/v1/auth/mfa/enable",
        json={"mfa_token": "", "code": pyotp.TOTP(secret).now()},
        headers=headers,
    )
    login = await client.post(
        "/api/v1/auth/login", json={"email": registered["email"], "password": "Sup3rSecret!"}
    )
    mfa_token = login.json()["mfa_token"]
    bad = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"})
    assert bad.status_code == 401
