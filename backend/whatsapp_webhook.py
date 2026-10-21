"""Receive WhatsApp messages and connect them to CRM leads."""

from datetime import datetime, timezone
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
import psycopg

from backend.lead_assignment import assign_lead_and_notify


router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp-webhook"])


def _message_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract message metadata from WhatsApp webhook payloads."""
    events: list[dict[str, Any]] = []
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return events

    for entry in entries:
        if not isinstance(entry, dict):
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
            contacts_by_wa_id = {
                contact.get("wa_id"): contact
                for contact in contacts
                if isinstance(contact, dict) and contact.get("wa_id")
            } if isinstance(contacts, list) else {}

            for message in messages:
                if not isinstance(message, dict):
                    continue
                sender = message.get("from")
                contact = contacts_by_wa_id.get(sender, {})
                profile = contact.get("profile", {})
                text = message.get("text")
                events.append({
                    "sender": sender,
                    "message_id": message.get("id"),
                    "message_type": message.get("type"),
                    "text": text.get("body") if isinstance(text, dict) else None,
                    "timestamp": message.get("timestamp"),
                    "profile_name": (
                        profile.get("name")
                        if isinstance(profile, dict)
                        else None
                    ),
                })
    return events


def _canonical_sender(value: Any) -> str | None:
    """Return complete international digits without a leading plus sign."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("+"):
        value = value[1:]
    if not value.isdigit() or not 11 <= len(value) <= 15:
        return None
    return value


def _message_datetime(timestamp: Any) -> datetime | None:
    """Convert a WhatsApp epoch timestamp to a UTC-naive database value."""
    if timestamp is None:
        return None
    try:
        parsed = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return parsed.replace(tzinfo=None)


def _database_connection() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("META_TEST_DB_HOST", "127.0.0.1"),
        port=int(os.getenv("META_TEST_DB_PORT", "5432")),
        dbname=os.getenv("META_TEST_DB_NAME", "meta_lead_test_db"),
        user=os.getenv("META_TEST_DB_USER", "postgres"),
        password=os.getenv("META_TEST_DB_PASSWORD", ""),
    )


def _find_lead(cursor: Any, phone: str) -> int | None:
    cursor.execute(
        """
        SELECT lead_id
        FROM public.leads
        WHERE regexp_replace(trim(phone), '^\\+', '') = %(phone)s
        ORDER BY lead_id
        LIMIT 1
        """,
        {"phone": phone},
    )
    row = cursor.fetchone()
    return int(row[0]) if row is not None else None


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


def _create_lead(cursor: Any, event: dict[str, Any], phone: str) -> int:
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

    cursor.execute(
        """
        INSERT INTO public.leads
            (name, phone, source, message, market_source_id,
             created_at, updated_at)
        VALUES (%(name)s, %(phone)s, 'WhatsApp', %(message)s,
                %(market_source_id)s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        RETURNING lead_id
        """,
        {
            "name": event.get("profile_name"),
            "phone": phone,
            "message": event.get("text"),
            "market_source_id": source[0],
        },
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("WhatsApp lead creation failed")
    return int(row[0])


def _insert_message(
    cursor: Any,
    event: dict[str, Any],
    lead_id: int,
    sales_person_id: int | None,
) -> None:
    cursor.execute(
        """
        INSERT INTO public.lead_messages
            (messages, message_datetime, message_lead_id,
             message_sales_person_id)
        VALUES (%(messages)s, COALESCE(%(message_datetime)s, CURRENT_TIMESTAMP),
                %(message_lead_id)s, %(message_sales_person_id)s)
        """,
        {
            "messages": event.get("text"),
            "message_datetime": _message_datetime(event.get("timestamp")),
            "message_lead_id": lead_id,
            "message_sales_person_id": sales_person_id,
        },
    )


def _process_event(cursor: Any, event: dict[str, Any]) -> bool:
    phone = _canonical_sender(event.get("sender"))
    if phone is None:
        return False

    lead_id = _find_lead(cursor, phone)
    if lead_id is None:
        lead_id = _create_lead(cursor, event, phone)
        sales_person_id = assign_lead_and_notify(cursor, lead_id)
    else:
        sales_person_id = _active_sales_person(cursor, lead_id)

    _insert_message(cursor, event, lead_id, sales_person_id)
    return True


@router.get("")
def verify_whatsapp_webhook(request: Request) -> PlainTextResponse:
    """Verify a WhatsApp webhook subscription with the configured token."""
    query = request.query_params
    expected_token = os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN")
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
        payload = await request.json()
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
    if not events:
        return {"received": True, "message_events": 0, "messages": []}

    try:
        with _database_connection() as connection:
            try:
                with connection.cursor() as cursor:
                    stored = sum(_process_event(cursor, event)
                                 for event in events)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="Unable to process WhatsApp message",
        ) from error

    return {
        "received": True,
        "message_events": len(events),
        "stored_messages": stored,
        "messages": events,
    }
