"""Canonical phone handling for WhatsApp lead identity."""

import re
from typing import Any

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat


_PHONE_INPUT = re.compile(r"\+[0-9 ().-]+", re.ASCII)
_NATIONAL_PHONE_INPUT = re.compile(r"[0-9 ().-]+", re.ASCII)
_LEGACY_SEPARATORS = re.compile(r"[ ().-]+", re.ASCII)


def canonicalize_phone(value: Any) -> str | None:
    """Return a validated, explicit-international E.164 phone identity."""
    if not isinstance(value, str):
        return None
    if not value or _PHONE_INPUT.fullmatch(value) is None:
        return None
    try:
        parsed = phonenumbers.parse(value, None)
    except NumberParseException:
        return None
    if parsed.extension or not phonenumbers.is_valid_number(parsed):
        return None
    canonical_phone = phonenumbers.format_number(
        parsed,
        PhoneNumberFormat.E164,
    )
    return canonical_phone


def canonicalize_legacy_phone(
    value: Any,
    verified_region: Any = None,
) -> str | None:
    """Validate a legacy number without inferring its country."""
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("+"):
        if verified_region is not None:
            return None
        return canonicalize_phone(value)
    if (
        not isinstance(verified_region, str)
        or len(verified_region) != 2
        or verified_region not in phonenumbers.SUPPORTED_REGIONS
        or _NATIONAL_PHONE_INPUT.fullmatch(value) is None
    ):
        return None
    try:
        parsed = phonenumbers.parse(value, verified_region)
    except NumberParseException:
        return None
    if parsed.extension or not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, PhoneNumberFormat.E164)


def canonicalize_webhook_sender(value: Any) -> str | None:
    """Adapt Meta's international digits-only sender identifier to E.164."""
    if not isinstance(value, str):
        return None
    if value.startswith("+"):
        return canonicalize_phone(value)
    if not value.isascii() or not value.isdecimal():
        return None
    return canonicalize_phone(f"+{value}")


def mask_phone(value: Any) -> str:
    """Return only the final four ASCII digits for safe diagnostics."""
    if not isinstance(value, str):
        return "***"
    digits = "".join(character for character in value if "0" <= character <= "9")
    return f"***{digits[-4:]}" if digits else "***"


def legacy_digits_candidate(value: Any, canonical_phone: str) -> bool:
    """Detect possible digits-only legacy identity without associating it."""
    if not isinstance(value, str) or value.strip().startswith("+"):
        return False
    legacy_digits = _LEGACY_SEPARATORS.sub("", value.strip())
    return (
        bool(legacy_digits)
        and all("0" <= character <= "9" for character in legacy_digits)
        and legacy_digits == canonical_phone[1:]
    )
