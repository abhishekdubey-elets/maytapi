"""Transactional email sender (SMTP) with a minimal built-in template registry.

Rich HTML templates land in Phase 7; this provides real, working delivery for the notification queue now.
"""

from __future__ import annotations

from dataclasses import dataclass

import aiosmtplib
from email.message import EmailMessage

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("email")


@dataclass
class RenderedEmail:
    subject: str
    body: str


def render(template: str, context: dict) -> RenderedEmail:
    """Render a named transactional template. Falls back to a generic body for unknown templates."""
    name = context.get("full_name") or context.get("email") or "there"
    dash = settings.dashboard_url
    match template:
        case "welcome":
            return RenderedEmail("Welcome to OpenMaytapi", f"Hi {name}, your account is ready. {dash}")
        case "verify_email":
            link = f"{dash}/verify-email?token={context.get('token', '')}"
            return RenderedEmail("Verify your email", f"Confirm your email: {link}")
        case "password_reset":
            link = f"{dash}/reset-password?token={context.get('token', '')}"
            return RenderedEmail("Reset your password", f"Reset your password: {link}")
        case "team_invitation":
            link = f"{dash}/invite/accept?token={context.get('token', '')}"
            return RenderedEmail(
                "You've been invited to a team", f"Join the team on OpenMaytapi: {link}"
            )
        case "payment_failed":
            return RenderedEmail("Payment failed", f"Your last payment failed. Update billing at {dash}/billing")
        case "invoice":
            return RenderedEmail("Your invoice", f"A new invoice is available: {context.get('url', dash)}")
        case _:
            return RenderedEmail("Notification from OpenMaytapi", str(context))


async def send_email(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    await aiosmtplib.send(
        message,
        hostname=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_user or None,
        password=settings.smtp_password or None,
        start_tls=settings.smtp_tls,
    )
    logger.info("email_sent", to=to, subject=subject)
