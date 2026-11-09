"""Helpers for validating WhatsApp Cloud API responses."""

from typing import Any


def definite_provider_rejection(response: Any) -> bool:
    """Return whether a Meta response proves that the message was rejected."""
    status_code = getattr(response, "status_code", None)
    if (
        not isinstance(status_code, int)
        or isinstance(status_code, bool)
        or not 400 <= status_code < 500
        or status_code == 408
    ):
        return False
    try:
        body = response.json()
    except (AttributeError, ValueError):
        return False
    return (
        isinstance(body, dict)
        and isinstance(body.get("error"), dict)
    )


def confirmed_provider_message_id(response: Any) -> str | None:
    if not getattr(response, "ok", False):
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or body.get("error") is not None:
        return None
    messages = body.get("messages")
    if not isinstance(messages, list) or len(messages) != 1:
        return None
    message = messages[0]
    message_id = message.get("id") if isinstance(message, dict) else None
    if (
        not isinstance(message_id, str)
        or not 1 <= len(message_id) <= 512
        or any(
            not character.isascii()
            or not (character.isalnum() or character in "._:-")
            for character in message_id
        )
    ):
        return None
    return message_id
