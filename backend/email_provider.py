"""Server-side SMTP delivery for CRM email."""

from dataclasses import dataclass
from email.message import EmailMessage
import os
import re
import smtplib
import ssl


_EMAIL_PATTERN = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
    r"\.[A-Za-z]{2,}",
    re.ASCII,
)


class EmailConfigurationError(RuntimeError):
    """Raised when the backend email provider is not configured safely."""


class EmailDeliveryError(RuntimeError):
    """Raised when the SMTP server does not accept a message."""


@dataclass(frozen=True)
class SMTPSettings:
    host: str
    port: int
    sender_email: str
    username: str | None
    password: str | None
    use_ssl: bool
    timeout_seconds: int


def smtp_settings() -> SMTPSettings:
    """Load SMTP settings without returning credentials to API callers."""
    host = os.getenv("EMAIL_SMTP_HOST", "").strip()
    sender_email = os.getenv("EMAIL_FROM_ADDRESS", "").strip()
    if not host or not sender_email:
        raise EmailConfigurationError(
            "Email delivery is not configured. Set EMAIL_SMTP_HOST and "
            "EMAIL_FROM_ADDRESS in the backend environment."
        )
    if len(sender_email) > 320 or _EMAIL_PATTERN.fullmatch(sender_email) is None:
        raise EmailConfigurationError(
            "EMAIL_FROM_ADDRESS must be a valid email address."
        )

    try:
        port = int(os.getenv("EMAIL_SMTP_PORT", "587"))
        timeout_seconds = int(os.getenv("EMAIL_SMTP_TIMEOUT_SECONDS", "20"))
    except ValueError as error:
        raise EmailConfigurationError(
            "Email SMTP port and timeout must be integers."
        ) from error
    if not 1 <= port <= 65535:
        raise EmailConfigurationError("EMAIL_SMTP_PORT is out of range.")
    if not 1 <= timeout_seconds <= 120:
        raise EmailConfigurationError(
            "EMAIL_SMTP_TIMEOUT_SECONDS must be between 1 and 120."
        )

    use_ssl_value = os.getenv("EMAIL_SMTP_USE_SSL", "false").strip().lower()
    if use_ssl_value not in {"true", "false"}:
        raise EmailConfigurationError(
            "EMAIL_SMTP_USE_SSL must be true or false."
        )

    username = os.getenv("EMAIL_SMTP_USERNAME", "").strip() or None
    password = os.getenv("EMAIL_SMTP_PASSWORD", "") or None
    if (username is None) != (password is None):
        raise EmailConfigurationError(
            "Configure both EMAIL_SMTP_USERNAME and EMAIL_SMTP_PASSWORD, "
            "or leave both empty."
        )

    return SMTPSettings(
        host=host,
        port=port,
        sender_email=sender_email,
        username=username,
        password=password,
        use_ssl=use_ssl_value == "true",
        timeout_seconds=timeout_seconds,
    )


def _safe_smtp_error(error: smtplib.SMTPException | OSError) -> str:
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return "SMTP authentication failed. Check the backend SMTP credentials."
    if isinstance(error, smtplib.SMTPConnectError):
        return "The SMTP server rejected the connection."
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return "The SMTP server rejected this recipient."
    if isinstance(error, smtplib.SMTPDataError):
        return "The SMTP server rejected the message."
    if isinstance(error, smtplib.SMTPServerDisconnected):
        return "The SMTP server disconnected before accepting the message."
    if isinstance(error, OSError):
        return "Could not connect securely to the configured SMTP server."
    return "The SMTP server did not accept the message."


def send_email(
    settings: SMTPSettings,
    recipient_email: str,
    subject: str,
    description: str,
) -> None:
    """Send one private-to-recipient message and require SMTP acceptance."""
    message = EmailMessage()
    message["From"] = settings.sender_email
    message["To"] = recipient_email
    message["Subject"] = subject
    message.set_content(description)

    try:
        if settings.use_ssl:
            with smtplib.SMTP_SSL(
                settings.host,
                settings.port,
                timeout=settings.timeout_seconds,
                context=ssl.create_default_context(),
            ) as server:
                if settings.username is not None and settings.password is not None:
                    server.login(settings.username, settings.password)
                refused = server.send_message(
                    message,
                    from_addr=settings.sender_email,
                    to_addrs=[recipient_email],
                )
        else:
            with smtplib.SMTP(
                settings.host,
                settings.port,
                timeout=settings.timeout_seconds,
            ) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                if settings.username is not None and settings.password is not None:
                    server.login(settings.username, settings.password)
                refused = server.send_message(
                    message,
                    from_addr=settings.sender_email,
                    to_addrs=[recipient_email],
                )
    except (smtplib.SMTPException, OSError) as error:
        raise EmailDeliveryError(_safe_smtp_error(error)) from error

    if refused:
        raise EmailDeliveryError("The SMTP server rejected this recipient.")
