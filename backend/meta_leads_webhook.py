"""Dedicated Meta Lead Ads webhook for the separately configured SIR app."""

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
import requests

from backend.config import (
    meta_leads_app_secret,
    meta_leads_graph_api_version,
    meta_leads_page_access_token,
    meta_leads_page_id,
    meta_leads_webhook_verify_token,
)
from backend.database import engine
from backend.date_time import opt_in_utc_timestamp_metadata_cursor
from backend.lead_assignment import assign_lead_and_notify
from backend.lead_scoring.v1.service import refresh_lead_safely
from backend.lead_phone_identity import (
    classify_lead_phone_rows,
    lock_canonical_phone,
)
from backend.whatsapp_phone import canonicalize_phone
from test_meta_lead import normalize_lead


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/meta-leads/webhook", tags=["meta-leads-webhook"])
REQUEST_TIMEOUT_SECONDS = 20
META_LEAD_ID_PATTERN = re.compile(r"[0-9]{1,64}")
META_SIGNATURE_PATTERN = re.compile(r"sha256=[0-9a-f]{64}")


class MetaLeadAPIError(RuntimeError):
    """Raised when Meta returns an unusable lead response."""


def _webhook_settings() -> tuple[str, str, str, str]:
    try:
        return (
            meta_leads_app_secret(),
            meta_leads_page_access_token(),
            meta_leads_page_id(),
            meta_leads_graph_api_version(),
        )
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Meta Lead Ads integration is not configured",
        ) from error


def _valid_signature(body: bytes, signature: str | None, secret: str) -> bool:
    if signature is None or META_SIGNATURE_PATTERN.fullmatch(signature) is None:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _lead_events(payload: dict[str, Any]) -> list[tuple[str, str, str]]:
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        raise HTTPException(status_code=400, detail="Invalid Meta webhook payload")

    events: list[tuple[str, str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_page_id = str(entry.get("id") or "")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict) or change.get("field") != "leadgen":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            leadgen_id = str(value.get("leadgen_id") or "")
            if META_LEAD_ID_PATTERN.fullmatch(leadgen_id) is None:
                logger.warning("Ignoring Meta lead event without a valid lead ID")
                continue
            page_id = str(value.get("page_id") or entry_page_id)
            form_id = str(value.get("form_id") or "")
            events.append((leadgen_id, page_id, form_id))
    return events


def _get_lead(leadgen_id: str, access_token: str, version: str) -> dict[str, Any]:
    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{leadgen_id}",
            params={
                "access_token": access_token,
                "fields": (
                    "id,created_time,field_data,form_id,page_id,campaign_id"
                ),
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        data = response.json()
    except (requests.RequestException, ValueError) as error:
        raise MetaLeadAPIError("Meta lead retrieval failed") from error

    if not response.ok or not isinstance(data, dict) or data.get("error"):
        raise MetaLeadAPIError("Meta lead retrieval failed")
    if str(data.get("id") or "") != leadgen_id:
        raise MetaLeadAPIError("Meta returned an unexpected lead")
    return data


def _save_lead_to_crm(lead_data: dict[str, str | None]) -> bool:
    """Insert into the shared CRM database and run its existing assignment flow."""
    created_at_value = lead_data.get("created_at")
    if isinstance(created_at_value, str):
        created_at = datetime.fromisoformat(
            created_at_value.replace("Z", "+00:00")
        )
    elif isinstance(created_at_value, datetime):
        created_at = created_at_value
    else:
        created_at = datetime.now(timezone.utc)
    if created_at.tzinfo is not None:
        created_at = created_at.astimezone(timezone.utc).replace(tzinfo=None)

    leadgen_id = str(lead_data.get("leadgen_id") or "")
    if META_LEAD_ID_PATTERN.fullmatch(leadgen_id) is None:
        raise ValueError("Meta returned an invalid lead ID")

    canonical_phone = canonicalize_phone(lead_data.get("phone"))
    connection = engine.raw_connection()
    try:
        with connection.cursor() as cursor:
            if canonical_phone is not None:
                lock_canonical_phone(cursor, canonical_phone)
                cursor.execute(
                    """
                    SELECT lead_id, phone, canonical_phone
                    FROM public.leads
                    """
                )
                match = classify_lead_phone_rows(
                    cursor.fetchall(),
                    canonical_phone,
                )
                if match.status != "not_found":
                    connection.rollback()
                    logger.info("Skipping Meta lead matching an existing phone")
                    return False

            cursor.execute(
                """
                SELECT market_source_id
                FROM public.market_sources
                WHERE name = %s
                ORDER BY market_source_id
                LIMIT 1
                """,
                ("Meta Ads",),
            )
            source_row = cursor.fetchone()
            if source_row is None:
                raise RuntimeError("Meta Ads market source is not configured")

            opt_in_utc_timestamp_metadata_cursor(cursor)
            cursor.execute(
                """
                INSERT INTO public.leads
                    (name, email, phone, canonical_phone, source, message,
                     campaign_id, location, priority_id, market_source_id,
                     meta_leadgen_id, created_at, updated_at)
                VALUES
                    (%(name)s, %(email)s, %(phone)s, %(canonical_phone)s,
                     'Meta Ads', %(message)s, %(campaign_id)s, %(location)s,
                     NULL, %(market_source_id)s, %(meta_leadgen_id)s,
                     %(created_at)s, %(updated_at)s)
                ON CONFLICT DO NOTHING
                RETURNING lead_id
                """,
                {
                    "name": lead_data.get("name"),
                    "email": lead_data.get("email"),
                    "phone": canonical_phone,
                    "canonical_phone": canonical_phone,
                    "message": lead_data.get("enquiry"),
                    "campaign_id": lead_data.get("campaign_id"),
                    "location": lead_data.get("location"),
                    "market_source_id": source_row[0],
                    "meta_leadgen_id": leadgen_id,
                    "created_at": created_at,
                    "updated_at": datetime.now(timezone.utc).replace(tzinfo=None),
                },
            )
            inserted = cursor.fetchone()
            if inserted is None:
                connection.rollback()
                logger.info("Skipping duplicate Meta lead")
                return False

            lead_id = int(inserted[0])
            assign_lead_and_notify(cursor, lead_id)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    refresh_lead_safely(lead_id)
    return True

@router.get("")
def verify_meta_leads_webhook(request: Request) -> PlainTextResponse:
    try:
        expected_token = meta_leads_webhook_verify_token()
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Meta Lead Ads webhook is not configured",
        ) from error

    query = request.query_params
    challenge = query.get("hub.challenge")
    if (
        query.get("hub.mode") == "subscribe"
        and query.get("hub.verify_token") == expected_token
        and challenge is not None
    ):
        return PlainTextResponse(content=challenge, status_code=200)
    raise HTTPException(
        status_code=403,
        detail="Meta Lead Ads webhook verification failed",
    )


@router.post("")
async def receive_meta_leads_webhook(request: Request) -> dict[str, Any]:
    app_secret, access_token, allowed_page_id, version = _webhook_settings()
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if not _valid_signature(body, signature, app_secret):
        logger.warning("Meta Lead Ads webhook signature authentication failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid Meta Lead Ads webhook signature",
        )

    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(
            status_code=400,
            detail="Invalid Meta Lead Ads webhook JSON payload",
        ) from error
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid Meta Lead Ads webhook payload",
        )

    events = _lead_events(payload)
    inserted_count = 0
    duplicate_count = 0
    ignored_count = 0
    for leadgen_id, event_page_id, event_form_id in events:
        if event_page_id != allowed_page_id:
            ignored_count += 1
            logger.warning("Ignoring Meta Lead Ads event for an unconfigured Page")
            continue

        try:
            lead = _get_lead(leadgen_id, access_token, version)
            page_id = event_page_id or str(lead.get("page_id") or "")
            lead_data = normalize_lead(
                {
                    **lead,
                    "form_id": event_form_id or lead.get("form_id"),
                },
                page_id,
                event_form_id,
            )
            if not _save_lead_to_crm(lead_data):
                duplicate_count += 1
                continue
            inserted_count += 1
        except MetaLeadAPIError as error:
            logger.error(
                "Meta Lead Ads API request failed (error_type=%s)",
                type(error).__name__,
            )
            raise HTTPException(
                status_code=502,
                detail="Unable to retrieve Meta lead",
            ) from None
        except Exception as error:
            logger.error(
                "Meta lead CRM processing failed (error_type=%s)",
                type(error).__name__,
            )
            raise HTTPException(
                status_code=502,
                detail="Unable to save Meta lead to CRM",
            ) from None

    return {
        "received": True,
        "processed": inserted_count + duplicate_count,
        "inserted": inserted_count,
        "duplicates": duplicate_count,
        "ignored": ignored_count,
    }
