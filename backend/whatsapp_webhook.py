"""Receive WhatsApp messages, connect them to CRM leads, and reply once."""

import asyncio
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
import psycopg
import requests
from psycopg.types.json import Jsonb

from backend.config import (
    meta_app_secret,
    whatsapp_initial_auto_reply_enabled,
    whatsapp_app_secret,
    whatsapp_embedded_signup_enabled,
    whatsapp_graph_api_version,
    whatsapp_webhook_verify_token,
)
from backend.date_time import opt_in_utc_timestamp_metadata_cursor
from backend.lead_assignment import assign_lead_and_notify
from backend.lead_scoring.v1.service import refresh_pending_scores_safely
from backend.lead_phone_identity import (
    lock_canonical_phone,
)
from backend.whatsapp_provider import confirmed_provider_message_id
from backend.whatsapp_followups import cancel_followups_for_customer_reply
from backend.whatsapp_phone import (
    mask_phone,
)


router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp-webhook"])
logger = logging.getLogger(__name__)
COMMON_AUTOMATIC_REPLY = (
    "Hi! 😊 Thank you for your interest in our services. "
    "How can I help you with your requirements?"
)
OUTGOING_MESSAGE_MARKER = "[[crm-sales-person-outgoing-v1]]"
WHATSAPP_REQUEST_TIMEOUT_SECONDS = 15
META_TIMESTAMP_MAX_FUTURE_SKEW = timedelta(minutes=5)
META_SIGNATURE_PATTERN = re.compile(r"sha256=[0-9a-f]{64}")
NOT_INTERESTED_MESSAGE_PATTERN = re.compile(
    r"^(?:no[, ]+)?(?:(?:i am|i'm)\s+)?not interested"
    r"(?:\s+in\s+(?:this|your offer))?"
    r"(?:[, ]+(?:thanks?|thank you))?[.! ]*$",
    re.IGNORECASE,
)
WHATSAPP_REENGAGEMENT_MESSAGE_PATTERN = re.compile(
    r"^(?:i am interested|i'm interested|tell me more|"
    r"please contact me|please follow up|"
    r"i'd like to know more|i would like to know more|"
    r"let's proceed|lets proceed)[.! ]*$",
    re.IGNORECASE,
)


def _is_valid_meta_signature(
    body: bytes,
    signature: str | None,
    app_secret: str,
) -> bool:
    return _meta_signature_failure_reason(body, signature, app_secret) is None


def _meta_signature_failure_reason(
    body: bytes,
    signature: str | None,
    app_secret: str,
) -> str | None:
    if signature is None:
        return "missing"
    if META_SIGNATURE_PATTERN.fullmatch(signature) is None:
        return "malformed"
    expected_signature = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_signature, signature):
        return "mismatch"
    return None


def _webhook_app_secret(request: Request) -> str:
    if request.url.path == "/webhook":
        return meta_app_secret()
    return whatsapp_app_secret()


def _validated_referral(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        logger.warning("Ignoring malformed WhatsApp referral metadata")
        return None
    try:
        json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        logger.warning("Ignoring malformed WhatsApp referral metadata")
        return None
    return value


def _message_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract message metadata from WhatsApp webhook payloads."""
    events: list[dict[str, Any]] = []
    configured_phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    configured_business_account_id = os.getenv(
        "WHATSAPP_BUSINESS_ACCOUNT_ID"
    )
    registry_enabled = whatsapp_embedded_signup_enabled()
    registered_connections: dict[str, dict[str, Any]] = {}
    if registry_enabled:
        from backend.whatsapp_connections import active_connection_index

        registered_connections = active_connection_index()
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return events

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if (
            configured_business_account_id
            and entry.get("id") != configured_business_account_id
            and entry.get("id") not in {
                connection["whatsapp_business_account_id"]
                for connection in registered_connections.values()
            }
        ):
            logger.warning(
                "Ignoring WhatsApp webhook event for an unconfigured "
                "business account"
            )
            continue
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            messages = value.get("messages", [])
            if not isinstance(messages, list):
                continue

            contacts = value.get("contacts", [])
            metadata = value.get("metadata", {})
            phone_number_id = (
                metadata.get("phone_number_id")
                if isinstance(metadata, dict)
                else None
            )
            if (
                (
                    registry_enabled
                    and phone_number_id not in registered_connections
                    and phone_number_id != configured_phone_number_id
                )
                or (
                    not registry_enabled
                    and configured_phone_number_id
                    and phone_number_id != configured_phone_number_id
                )
            ):
                logger.warning(
                    "Ignoring WhatsApp webhook event for an unconfigured "
                    "phone number"
                )
                continue
            business_phone = (
                metadata.get("display_phone_number")
                if isinstance(metadata, dict)
                else None
            )
            contacts_by_wa_id = {
                contact.get("wa_id"): contact
                for contact in contacts
                if isinstance(contact, dict) and contact.get("wa_id")
            } if isinstance(contacts, list) else {}

            for message in messages:
                if not isinstance(message, dict):
                    continue
                sender = message.get("from")
                contact_id = (
                    sender[1:]
                    if isinstance(sender, str) and sender.startswith("+")
                    else sender
                )
                contact = contacts_by_wa_id.get(
                    sender, contacts_by_wa_id.get(contact_id, {})
                )
                profile = contact.get("profile", {})
                text = message.get("text")
                referral = _validated_referral(message.get("referral"))
                events.append({
                    "sender": sender,
                    "business_phone": business_phone,
                    "phone_number_id": phone_number_id,
                    "connection_id": (
                        registered_connections.get(phone_number_id, {}).get(
                            "connection_id"
                        )
                    ),
                    "connection_type": (
                        registered_connections.get(phone_number_id, {}).get(
                            "connection_type", "legacy"
                        )
                    ),
                    "message_id": message.get("id"),
                    "message_type": message.get("type"),
                    "text": text.get("body") if isinstance(text, dict) else None,
                    "referral": referral,
                    "timestamp": message.get("timestamp"),
                    "profile_name": (
                        profile.get("name")
                        if isinstance(profile, dict)
                        else None
                    ),
                })
    return events


def _is_not_interested_message(
    message_type: Any,
    message_text: Any,
) -> bool:
    if message_type != "text" or not isinstance(message_text, str):
        return False
    normalized = " ".join(
        message_text.replace("\u2019", "'").casefold().split()
    )
    return NOT_INTERESTED_MESSAGE_PATTERN.fullmatch(normalized) is not None


def _is_explicit_whatsapp_reengagement(
    message_type: Any,
    message_text: Any,
) -> bool:
    if message_type != "text" or not isinstance(message_text, str):
        return False
    normalized = " ".join(
        message_text.replace("\u2019", "'").casefold().split()
    )
    return (
        WHATSAPP_REENGAGEMENT_MESSAGE_PATTERN.fullmatch(normalized)
        is not None
    )


def _message_datetime(timestamp: Any) -> datetime | None:
    """Convert a WhatsApp epoch timestamp to a UTC-naive database value."""
    parsed = _provider_message_datetime(timestamp)
    return parsed.replace(tzinfo=None) if parsed is not None else None


def _message_received_at(timestamp: Any) -> datetime:
    """Preserve the legacy field without treating invalid time as provider time."""
    return _provider_message_datetime(timestamp) or _utc_now()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _provider_message_datetime(
    timestamp: Any,
    *,
    now: datetime | None = None,
) -> datetime | None:
    """Parse and bound Meta's integer Unix-seconds event timestamp."""
    if isinstance(timestamp, bool):
        return None
    if isinstance(timestamp, int):
        if timestamp < 0:
            return None
        epoch_seconds = timestamp
    elif isinstance(timestamp, str) and re.fullmatch(r"[0-9]{1,20}", timestamp):
        epoch_seconds = int(timestamp)
    else:
        return None
    try:
        event_at = datetime.fromtimestamp(epoch_seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    current_time = now or datetime.now(timezone.utc)
    if event_at > current_time + META_TIMESTAMP_MAX_FUTURE_SKEW:
        return None
    return event_at


def _is_within_customer_service_window(
    message_at: datetime | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Fail closed unless the provider event time is within the last 24 hours."""
    if message_at is None or message_at.tzinfo is None:
        return False
    current_time = now or _utc_now()
    if current_time.tzinfo is None:
        return False
    return current_time - timedelta(hours=24) < message_at <= current_time


def _database_connection() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("META_TEST_DB_HOST", "127.0.0.1"),
        port=int(os.getenv("META_TEST_DB_PORT", "5432")),
        dbname=os.getenv("META_TEST_DB_NAME", "meta_lead_test_db"),
        user=os.getenv("META_TEST_DB_USER", "postgres"),
        password=os.getenv("META_TEST_DB_PASSWORD", ""),
    )


def _find_lead(
    cursor: Any,
    phone: str,
) -> tuple[str, int | None, tuple[int, ...]]:
    cursor.execute(
        """
        SELECT lead_id
        FROM public.leads
        WHERE phone = %(phone)s
           OR regexp_replace(phone, '[^0-9]', '', 'g') = %(phone)s
           OR regexp_replace(canonical_phone, '^\\+', '') = %(phone)s
        ORDER BY lead_id
        """,
        {"phone": phone},
    )
    candidate_ids = tuple(sorted({int(row[0]) for row in cursor.fetchall()}))
    if len(candidate_ids) > 1:
        return "ambiguous", None, candidate_ids
    if candidate_ids:
        return "matched", candidate_ids[0], candidate_ids
    return "not_found", None, ()


def _lock_phone_identity(cursor: Any, phone: str) -> None:
    lock_canonical_phone(cursor, phone)
    if phone.isascii() and phone.isdecimal():
        lock_canonical_phone(cursor, f"+{phone}")


def _active_sales_person(cursor: Any, lead_id: int) -> int | None:
    cursor.execute(
        """
        SELECT la.user_id
        FROM public.lead_assignments AS la
        JOIN public.users AS u ON u.user_id = la.user_id
        WHERE la.lead_id = %(lead_id)s
          AND la.unassigned_at IS NULL
          AND u.user_type_id = 3
          AND u.status = 1
        ORDER BY la.assigned_at DESC, la.id DESC
        LIMIT 1
        """,
        {"lead_id": lead_id},
    )
    row = cursor.fetchone()
    return int(row[0]) if row is not None else None


def _whatsapp_market_source_id(cursor: Any) -> int:
    cursor.execute(
        """
        SELECT market_source_id
        FROM public.market_sources
        WHERE name = 'WhatsApp'
        LIMIT 1
        """,
        (),
    )
    source = cursor.fetchone()
    if source is None:
        raise RuntimeError("WhatsApp market source is not configured")
    return int(source[0])


def _create_lead(
    cursor: Any,
    event: dict[str, Any],
    phone: str,
) -> int | None:
    market_source_id = _whatsapp_market_source_id(cursor)

    opt_in_utc_timestamp_metadata_cursor(cursor)
    cursor.execute(
        """
        INSERT INTO public.leads
            (name, phone, canonical_phone, source, message, market_source_id,
             created_at, updated_at)
        VALUES (%(name)s, %(phone)s, %(canonical_phone)s, %(source)s,
                %(message)s, %(market_source_id)s,
                timezone('UTC', CURRENT_TIMESTAMP),
                timezone('UTC', CURRENT_TIMESTAMP))
        ON CONFLICT (canonical_phone)
            WHERE canonical_phone IS NOT NULL DO NOTHING
        RETURNING lead_id
        """,
        {
            "name": event.get("profile_name"),
            "phone": phone,
            "canonical_phone": None,
            "source": "WhatsApp",
            "message": event.get("text"),
            "market_source_id": market_source_id,
        },
    )
    row = cursor.fetchone()
    cursor.execute("SET LOCAL crm.timestamp_convention = ''")
    if row is None:
        return None
    return int(row[0])


def _resolve_or_create_lead(
    cursor: Any,
    event: dict[str, Any],
    phone: str,
) -> tuple[str, int | None, bool, tuple[int, ...]]:
    _lock_phone_identity(cursor, phone)
    outcome, lead_id, candidate_ids = _find_lead(cursor, phone)
    if outcome != "not_found":
        return outcome, lead_id, False, candidate_ids

    lead_id = _create_lead(cursor, event, phone)
    if lead_id is not None:
        return "created", lead_id, True, (lead_id,)

    outcome, lead_id, candidate_ids = _find_lead(cursor, phone)
    return (
        outcome if outcome != "not_found" else "ambiguous",
        lead_id,
        False,
        candidate_ids,
    )


def _insert_message(
    cursor: Any,
    event: dict[str, Any],
    lead_id: int,
    sales_person_id: int | None,
) -> bool:
    values = {
        "messages": event.get("text"),
        "message_datetime": _message_datetime(event.get("timestamp")),
        "message_lead_id": lead_id,
        "message_sales_person_id": sales_person_id,
        "connection_id": event.get("connection_id"),
        "whatsapp_referral": (
            Jsonb(event["referral"])
            if isinstance(event.get("referral"), dict)
            else None
        ),
    }
    if whatsapp_embedded_signup_enabled():
        cursor.execute(
            """
            INSERT INTO public.lead_messages
                (messages, message_datetime, message_lead_id,
                 message_sales_person_id, whatsapp_connection_id,
                 whatsapp_referral)
            VALUES (%(messages)s,
                    COALESCE(
                        %(message_datetime)s,
                        timezone('UTC', CURRENT_TIMESTAMP)
                    ),
                    %(message_lead_id)s, %(message_sales_person_id)s,
                    %(connection_id)s, %(whatsapp_referral)s)
            RETURNING 1
            """,
            values,
        )
    else:
        cursor.execute(
            """
            INSERT INTO public.lead_messages
                (messages, message_datetime, message_lead_id,
                 message_sales_person_id, whatsapp_referral)
            VALUES (%(messages)s,
                    COALESCE(
                        %(message_datetime)s,
                        timezone('UTC', CURRENT_TIMESTAMP)
                    ),
                    %(message_lead_id)s, %(message_sales_person_id)s,
                    %(whatsapp_referral)s)
            RETURNING 1
            """,
            values,
        )
    return cursor.fetchone() is not None


def _claim_incoming_message(
    cursor: Any,
    message_id: str,
    received_at: datetime,
    provider_event_at: datetime | None,
    *,
    sender_e164: str,
    message_type: str,
    message_text: str | None,
    connection_id: int | None = None,
) -> bool:
    cursor.execute(
        """
        SELECT public.record_verified_whatsapp_inbound(
            %(message_id)s,
            %(sender_e164)s,
            %(message_type)s,
            %(message_text)s,
            %(received_at)s,
            %(provider_event_at)s
        )
        """,
        {
            "message_id": message_id,
            "sender_e164": sender_e164,
            "message_type": message_type,
            "message_text": message_text,
            "received_at": received_at,
            "provider_event_at": provider_event_at,
        },
    )
    result = cursor.fetchone()
    if result is not None and result[0] is True:
        if connection_id is not None:
            cursor.execute(
                """
                UPDATE public.whatsapp_processed_messages
                SET whatsapp_connection_id = %(connection_id)s
                WHERE message_id = %(message_id)s
                """,
                {
                    "connection_id": connection_id,
                    "message_id": message_id,
                },
            )
        return True

    cursor.execute(
        """
        SELECT sender_e164, provider_message_id, message_type,
               message_content_sha256, provider_event_at
        FROM public.whatsapp_processed_messages
        WHERE message_id = %(message_id)s
          AND direction = 'inbound'
          AND signature_verified IS TRUE
        """,
        {"message_id": message_id},
    )
    existing = cursor.fetchone()
    expected_hash = (
        hashlib.sha256(message_text.encode("utf-8")).hexdigest()
        if message_text is not None else None
    )
    if existing is not None and (
        existing[0] != sender_e164
        or existing[1] != message_id
        or existing[2] != message_type
        or existing[3] != expected_hash
        or existing[4] != provider_event_at
    ):
        logger.warning(
            "Conflicting duplicate verified WhatsApp event ignored"
        )
    return False


def _is_customer_opt_out(
    cursor: Any,
    message_type: Any,
    message_text: Any,
) -> bool:
    cursor.execute(
        """
        SELECT public.is_whatsapp_opt_out_message(
            %(message_type)s,
            %(message_text)s
        )
        """,
        {
            "message_type": message_type,
            "message_text": (
                message_text if isinstance(message_text, str) else None
            ),
        },
    )
    result = cursor.fetchone()
    return result is not None and result[0] is True


def _fallback_message_dedupe_id(event: dict[str, Any]) -> str | None:
    """Fingerprint an ID-less webhook only when it has a stable event time."""
    received_at = _message_datetime(event.get("timestamp"))
    if received_at is None:
        return None

    fingerprint_fields = {
        "sender": event.get("sender"),
        "business_phone": event.get("business_phone"),
        "message_type": event.get("message_type"),
        "text": event.get("text"),
        "timestamp": received_at.isoformat(),
    }
    canonical = json.dumps(
        fingerprint_fields,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"crm:whatsapp-event-fingerprint:{fingerprint}"


def _claim_common_reply(
    cursor: Any,
    lead_id: int,
    sales_person_id: int,
    message_id: str,
) -> bool:
    cursor.execute(
        """
        INSERT INTO public.whatsapp_common_auto_replies
            (lead_id, inbound_message_id, sales_person_id,
             send_tracking_enabled, status)
        VALUES (%(lead_id)s, %(message_id)s, %(sales_person_id)s,
                true, 'processing')
        ON CONFLICT DO NOTHING
        RETURNING lead_id
        """,
        {
            "lead_id": lead_id,
            "sales_person_id": sales_person_id,
            "message_id": message_id,
        },
    )
    return cursor.fetchone() is not None


def _mark_common_reply_send_started(lead_id: int) -> bool:
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.whatsapp_common_auto_replies
                SET send_started_at = clock_timestamp(),
                    updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = %(lead_id)s
                  AND status = 'processing'
                  AND send_tracking_enabled IS TRUE
                  AND send_started_at IS NULL
                RETURNING lead_id
                """,
                {"lead_id": lead_id},
            )
            claimed = cursor.fetchone() is not None
        connection.commit()
        return claimed


def _record_unreconciled_common_reply_acceptance(
    claim: dict[str, Any],
    provider_message_id: str,
    accepted_at: datetime,
) -> None:
    """Persist confirmed provider acceptance without implying CRM completion."""
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.whatsapp_common_auto_replies
                SET status = 'unknown',
                    provider_message_id = %(provider_message_id)s,
                    accepted_at = %(accepted_at)s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = %(lead_id)s
                  AND status = 'processing'
                  AND provider_message_id IS NULL
                  AND accepted_at IS NULL
                RETURNING lead_id
                """,
                {
                    "lead_id": claim["lead_id"],
                    "provider_message_id": provider_message_id,
                    "accepted_at": accepted_at,
                },
            )
            cursor.fetchone()
        connection.commit()


def _common_reply_has_global_opt_out(claim: dict[str, Any]) -> bool:
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM public.whatsapp_consent_global_opt_outs
                    WHERE lead_id = %(lead_id)s
                      AND phone_e164 = %(phone)s
                )
                """,
                {"lead_id": claim["lead_id"], "phone": claim["phone"]},
            )
            result = cursor.fetchone()
            return result is not None and result[0] is True


def _common_reply_has_staff_revocation(claim: dict[str, Any]) -> bool:
    """Block an initial auto-reply while any campaign revocation is unresolved."""
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM public.whatsapp_consent_events AS revoked
                    WHERE revoked.lead_id = %(lead_id)s
                      AND revoked.phone_e164 = %(phone)s
                      AND revoked.event_type = 'revoked'
                      AND revoked.source_type = 'staff_revoke'
                      AND NOT EXISTS (
                          SELECT 1
                          FROM public.whatsapp_consent_events AS renewed
                          WHERE renewed.lead_id = revoked.lead_id
                            AND renewed.campaign_id = revoked.campaign_id
                            AND renewed.phone_e164 = revoked.phone_e164
                            AND renewed.event_type = 'granted'
                            AND renewed.source_type =
                                'customer_consent_form'
                            AND (renewed.event_at, renewed.event_id) >
                                (revoked.event_at, revoked.event_id)
                      )
                )
                """,
                {"lead_id": claim["lead_id"], "phone": claim["phone"]},
            )
            result = cursor.fetchone()
            return result is not None and result[0] is True


def _process_event(
    cursor: Any,
    event: dict[str, Any],
) -> tuple[bool, dict[str, Any] | None, bool]:
    phone = event.get("sender")
    if not isinstance(phone, str) or not phone:
        logger.info(
            "Ignoring WhatsApp inbound with invalid sender phone (%s)",
            mask_phone(event.get("sender")),
        )
        return False, None, False

    business_phone = event.get("business_phone")
    if isinstance(business_phone, str) and phone == business_phone:
        return False, None, False

    provider_message_at = _provider_message_datetime(event.get("timestamp"))
    received_at = _message_received_at(event.get("timestamp"))
    raw_message_id = event.get("message_id")
    message_id = (
        raw_message_id
        if isinstance(raw_message_id, str)
        and 1 <= len(raw_message_id) <= 512
        and all(
            character.isascii()
            and (character.isalnum() or character in "._:-")
            for character in raw_message_id
        )
        else None
    )
    dedupe_id = message_id or _fallback_message_dedupe_id(event)
    message_type = (
        event.get("message_type")
        if isinstance(event.get("message_type"), str)
        else "unknown"
    )
    message_text = (
        event.get("text") if isinstance(event.get("text"), str) else None
    )
    is_customer_opt_out = (
        message_id is not None
        and _is_customer_opt_out(cursor, message_type, message_text)
    )
    is_not_interested = (
        message_id is not None
        and _is_not_interested_message(message_type, message_text)
    )
    is_explicit_reengagement = (
        message_id is not None
        and not is_customer_opt_out
        and not is_not_interested
        and _is_explicit_whatsapp_reengagement(message_type, message_text)
    )
    if dedupe_id is not None:
        if message_id is not None:
            claimed = _claim_incoming_message(
                cursor,
                message_id,
                received_at,
                provider_message_at,
                sender_e164=phone,
                message_type=message_type,
                message_text=message_text,
                connection_id=event.get("connection_id"),
            )
        else:
            cursor.execute(
                """
                INSERT INTO public.whatsapp_processed_messages
                    (message_id, received_at)
                VALUES (%(message_id)s, %(received_at)s)
                ON CONFLICT (message_id) DO NOTHING
                RETURNING message_id
                """,
                {"message_id": dedupe_id, "received_at": received_at},
            )
            claimed = cursor.fetchone() is not None
        if not claimed:
            return False, None, False
    elif provider_message_at is None:
        logger.warning(
            "Verified WhatsApp event without a usable ID or event time "
            "could not be deduplicated"
        )

    resolution, lead_id, created, _candidate_ids = _resolve_or_create_lead(
        cursor,
        event,
        phone,
    )
    if resolution == "ambiguous" or lead_id is None:
        logger.warning(
            "WhatsApp inbound sender identity is ambiguous; event left "
            "unlinked (%s)",
            mask_phone(phone),
        )
        return True, None, False
    if resolution == "not_found":
        # No canonical match and no lead created: do not store or link message
        logger.info(
            "WhatsApp inbound sender identity not found; event left unlinked (%s)",
            mask_phone(phone),
        )
        return True, None, False
    if created:
        sales_person_id = assign_lead_and_notify(cursor, lead_id)
    else:
        sales_person_id = _active_sales_person(cursor, lead_id)

    cursor.execute(
        """
        SELECT lead_id
        FROM public.leads
        WHERE lead_id = %(lead_id)s
        FOR UPDATE
        """,
        {"lead_id": lead_id},
    )
    if not created:
        market_source_id = _whatsapp_market_source_id(cursor)
        cursor.execute(
            """
            UPDATE public.leads
            SET name = CASE
                    WHEN NULLIF(BTRIM(name), '') IS NULL
                    THEN NULLIF(BTRIM(%(name)s), '')
                    ELSE name
                END,
                source = 'WhatsApp',
                market_source_id = %(market_source_id)s,
                updated_at = CURRENT_TIMESTAMP
            WHERE lead_id = %(lead_id)s
            """,
            {
                "lead_id": lead_id,
                "name": event.get("profile_name"),
                "market_source_id": market_source_id,
            },
        )
    message_stored = _insert_message(cursor, event, lead_id, sales_person_id)
    if dedupe_id is not None:
        cursor.execute(
            """
            SELECT public.link_verified_whatsapp_message(
                %(message_id)s, %(lead_id)s
            )
            """,
            {"lead_id": lead_id, "message_id": dedupe_id},
        )
        cursor.fetchone()

    cancel_followups_for_customer_reply(
        cursor,
        lead_id=lead_id,
        inbound_at=provider_message_at or received_at,
        connection_id=event.get("connection_id"),
        reason=(
            "customer_not_interested"
            if is_not_interested
            else
            "customer_replied"
            if provider_message_at is not None
            else "unknown_inbound_event_time"
        ),
    )

    if is_not_interested:
        cursor.execute(
            """
            SELECT public.record_whatsapp_followup_not_interested(
                %(message_id)s, %(message_text)s
            )
            """,
            {
                "message_id": message_id,
                "message_text": message_text,
            },
        )
        result = cursor.fetchone()
        logger.info(
            "WhatsApp follow-up suppression event=not_interested "
            "lead_id=%s recorded=%s",
            lead_id,
            bool(result and result[0]),
        )
    elif is_explicit_reengagement:
        cursor.execute(
            """
            SELECT public.clear_whatsapp_followup_suppression(
                %(lead_id)s, %(message_id)s, %(message_text)s
            )
            """,
            {
                "lead_id": lead_id,
                "message_id": message_id,
                "message_text": message_text,
            },
        )
        result = cursor.fetchone()
        logger.info(
            "WhatsApp follow-up suppression event=customer_reengaged "
            "lead_id=%s cleared=%s",
            lead_id,
            bool(result and result[0]),
        )

    if is_customer_opt_out:
        cursor.execute(
            """
            SELECT public.record_whatsapp_customer_stop(%(message_id)s)
            """,
            {"message_id": message_id},
        )
        cursor.fetchone()

    if (
        not created
        or sales_person_id is None
        or message_id is None
        or is_customer_opt_out
        or event.get("connection_type") == "coexistence"
        or not _is_within_customer_service_window(provider_message_at)
    ):
        return True, None, message_stored

    if not whatsapp_initial_auto_reply_enabled():
        return True, None, message_stored

    if not _claim_common_reply(cursor, lead_id, sales_person_id, message_id):
        return True, None, message_stored

    return True, {
        "lead_id": lead_id,
        "sales_person_id": sales_person_id,
        "phone": phone,
        "message_id": message_id,
        "customer_message_at": provider_message_at,
    }, message_stored


def _set_common_reply_status(lead_id: int, status: str) -> None:
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.whatsapp_common_auto_replies
                SET status = %(status)s, updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = %(lead_id)s
                  AND status = 'processing'
                """,
                {"lead_id": lead_id, "status": status},
            )
        connection.commit()


def _store_common_reply(
    claim: dict[str, Any],
    provider_message_id: str,
    accepted_at: datetime,
) -> None:
    message_datetime = accepted_at.replace(tzinfo=None)
    with _database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT lead_id
                FROM public.leads
                WHERE lead_id = %(lead_id)s
                FOR UPDATE
                """,
                {"lead_id": claim["lead_id"]},
            )
            cursor.execute(
                """
                SELECT received_at
                FROM public.whatsapp_processed_messages
                WHERE message_id = %(message_id)s
                  AND lead_id = %(lead_id)s
                  AND direction = 'inbound'
                  AND signature_verified IS TRUE
                  AND sender_e164 = %(phone)s
                """,
                {
                    "message_id": claim["message_id"],
                    "lead_id": claim["lead_id"],
                    "phone": claim["phone"],
                },
            )
            inbound = cursor.fetchone()
            if inbound is None or inbound[0] is None:
                raise RuntimeError(
                    "Initial reply is missing its verified inbound event"
                )
            cursor.execute(
                """
                INSERT INTO public.lead_messages
                    (messages, message_datetime, message_lead_id,
                     message_sales_person_id)
                VALUES (%(messages)s, %(message_datetime)s, %(lead_id)s,
                        %(sales_person_id)s)
                """,
                {
                    "messages": (
                        f"{OUTGOING_MESSAGE_MARKER}{COMMON_AUTOMATIC_REPLY}"
                    ),
                    "message_datetime": message_datetime,
                    "lead_id": claim["lead_id"],
                    "sales_person_id": claim["sales_person_id"],
                },
            )
            cursor.execute(
                """
                UPDATE public.whatsapp_common_auto_replies
                SET status = 'replied',
                    provider_message_id = %(provider_message_id)s,
                    accepted_at = %(accepted_at)s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = %(lead_id)s
                  AND status = 'processing'
                RETURNING lead_id
                """,
                {
                    "lead_id": claim["lead_id"],
                    "provider_message_id": provider_message_id,
                    "accepted_at": accepted_at,
                },
            )
            if cursor.fetchone() is None:
                raise RuntimeError(
                    "Confirmed automatic reply claim is no longer processing"
                )
        connection.commit()


async def _send_common_reply(claim: dict[str, Any]) -> None:
    if not whatsapp_initial_auto_reply_enabled():
        _set_common_reply_status(claim["lead_id"], "failed")
        return

    if await asyncio.to_thread(_common_reply_has_staff_revocation, claim):
        _set_common_reply_status(claim["lead_id"], "failed")
        logger.info(
            "WhatsApp common automatic reply suppressed by unresolved "
            "staff revocation (lead_id=%s)",
            claim["lead_id"],
        )
        return

    if await asyncio.to_thread(_common_reply_has_global_opt_out, claim):
        _set_common_reply_status(claim["lead_id"], "failed")
        logger.info(
            "WhatsApp common automatic reply suppressed by customer opt-out "
            "(lead_id=%s)",
            claim["lead_id"],
        )
        return

    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not phone_number_id or not access_token:
        logger.error(
            "WhatsApp common automatic reply is not configured "
            "(lead_id=%s)",
            claim["lead_id"],
        )
        _set_common_reply_status(claim["lead_id"], "failed")
        return

    if not whatsapp_initial_auto_reply_enabled():
        _set_common_reply_status(claim["lead_id"], "failed")
        return

    try:
        send_started = await asyncio.to_thread(
            _mark_common_reply_send_started,
            claim["lead_id"],
        )
    except psycopg.Error as error:
        logger.error(
            "WhatsApp common automatic reply was not sent because its "
            "attempt could not be recorded (lead_id=%s, error_type=%s)",
            claim["lead_id"],
            type(error).__name__,
        )
        return
    if not send_started:
        logger.warning(
            "WhatsApp common automatic reply was not sent because its claim "
            "was no longer eligible (lead_id=%s)",
            claim["lead_id"],
        )
        return

    if await asyncio.to_thread(_common_reply_has_staff_revocation, claim):
        _set_common_reply_status(claim["lead_id"], "failed")
        logger.info(
            "WhatsApp common automatic reply suppressed by staff revocation "
            "before send (lead_id=%s)",
            claim["lead_id"],
        )
        return

    if not whatsapp_initial_auto_reply_enabled():
        _set_common_reply_status(claim["lead_id"], "failed")
        return

    customer_message_at = claim.get("customer_message_at")
    if not _is_within_customer_service_window(customer_message_at):
        _set_common_reply_status(claim["lead_id"], "failed")
        logger.info(
            "WhatsApp common automatic reply suppressed outside customer "
            "service window (lead_id=%s)",
            claim["lead_id"],
        )
        return

    try:
        api_version = whatsapp_graph_api_version()
    except RuntimeError:
        _set_common_reply_status(claim["lead_id"], "failed")
        logger.error(
            "WhatsApp common automatic reply was not sent because the "
            "Graph API version is missing or invalid (lead_id=%s)",
            claim["lead_id"],
        )
        return
    try:
        response = await asyncio.to_thread(
            requests.post,
            f"https://graph.facebook.com/{api_version}/"
            f"{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": claim["phone"],
                "type": "text",
                "text": {
                    "preview_url": False,
                    "body": COMMON_AUTOMATIC_REPLY,
                },
            },
            timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        logger.error(
            "WhatsApp common automatic reply outcome is unknown "
            "(lead_id=%s, error_type=%s)",
            claim["lead_id"],
            type(error).__name__,
        )
        _set_common_reply_status(claim["lead_id"], "unknown")
        return

    if not response.ok:
        logger.error(
            "WhatsApp rejected common automatic reply (lead_id=%s)",
            claim["lead_id"],
        )
        _set_common_reply_status(claim["lead_id"], "failed")
        return

    provider_message_id = confirmed_provider_message_id(response)
    if provider_message_id is None:
        logger.error(
            "WhatsApp common automatic reply confirmation was unusable "
            "(lead_id=%s)",
            claim["lead_id"],
        )
        _set_common_reply_status(claim["lead_id"], "unknown")
        return

    accepted_at = datetime.now(timezone.utc)
    try:
        await asyncio.to_thread(
            _store_common_reply,
            claim,
            provider_message_id,
            accepted_at,
        )
    except (psycopg.Error, RuntimeError) as error:
        try:
            await asyncio.to_thread(
                _record_unreconciled_common_reply_acceptance,
                claim,
                provider_message_id,
                accepted_at,
            )
        except (psycopg.Error, RuntimeError) as reconciliation_error:
            logger.error(
                "Confirmed WhatsApp reply acceptance could not be recorded "
                "(lead_id=%s, error_type=%s)",
                claim["lead_id"],
                type(reconciliation_error).__name__,
            )
        logger.error(
            "WhatsApp reply was accepted but CRM persistence is incomplete; "
            "automatic resend is blocked "
            "(lead_id=%s, error_type=%s)",
            claim["lead_id"],
            type(error).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Unable to save confirmed WhatsApp reply",
        ) from error
    logger.info(
        "WhatsApp common automatic reply confirmed (lead_id=%s)",
        claim["lead_id"],
    )


@router.get("")
def verify_whatsapp_webhook(request: Request) -> PlainTextResponse:
    """Verify a WhatsApp webhook subscription with the configured token."""
    query = request.query_params
    expected_token = whatsapp_webhook_verify_token()
    challenge = query.get("hub.challenge")
    if (
        query.get("hub.mode") == "subscribe"
        and expected_token
        and query.get("hub.verify_token") == expected_token
        and challenge is not None
    ):
        return PlainTextResponse(content=challenge, status_code=200)
    raise HTTPException(
        status_code=403,
        detail="WhatsApp webhook verification failed",
    )


@router.post("")
async def receive_whatsapp_webhook(request: Request) -> dict[str, Any]:
    """Process WhatsApp messages atomically without changing assignments."""
    try:
        app_secret = _webhook_app_secret(request)
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp webhook signature verification is not configured",
        ) from error

    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    failure_reason = _meta_signature_failure_reason(
        body,
        signature,
        app_secret,
    )
    if failure_reason is not None:
        logger.warning(
            "WhatsApp webhook signature rejected (reason=%s)",
            failure_reason,
        )
        raise HTTPException(
            status_code=401,
            detail="Invalid WhatsApp webhook signature",
        )

    try:
        payload = json.loads(body)
    except ValueError as error:
        raise HTTPException(
            status_code=400, detail="Invalid WhatsApp webhook JSON payload"
        ) from error

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid WhatsApp webhook payload",
        )

    events = _message_events(payload)
    coexistence_events = 0
    if whatsapp_embedded_signup_enabled():
        from backend.whatsapp_embedded_signup import (
            audit_coexistence_webhooks,
        )

        coexistence_events = audit_coexistence_webhooks(payload)
    if not events:
        return {
            "received": True,
            "message_events": 0,
            "stored_messages": 0,
            "coexistence_events_recorded": coexistence_events,
            "messages": [],
        }

    reply_claims: list[dict[str, Any]] = []
    try:
        with _database_connection() as connection:
            try:
                with connection.cursor() as cursor:
                    stored = 0
                    for event in events:
                        _processed, reply_claim, message_stored = (
                            _process_event(
                                cursor,
                                event,
                            )
                        )
                        if message_stored:
                            stored += 1
                        if reply_claim is not None:
                            reply_claims.append(reply_claim)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    except Exception as error:
        logger.error(
            "WhatsApp webhook message processing failed "
            "(error_type=%s, sqlstate=%s, constraint=%s)",
            type(error).__name__,
            getattr(error, "sqlstate", None),
            getattr(getattr(error, "diag", None), "constraint_name", None),
        )
        raise HTTPException(
            status_code=500,
            detail="Unable to process WhatsApp message",
        ) from error

    if stored:
        refresh_pending_scores_safely()

    for claim in reply_claims:
        await _send_common_reply(claim)

    return {
        "received": True,
        "message_events": len(events),
        "stored_messages": stored,
        "coexistence_events_recorded": coexistence_events,
        "messages": [
            {
                key: value
                for key, value in event.items()
                if key != "business_phone"
            }
            for event in events
        ],
    }
