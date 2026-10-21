"""Receive and log Instagram Business Login comment webhook events."""

import asyncio
import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
import requests
from sqlalchemy import text

from backend.ai_service import generate_product_reply
from backend.config import meta_graph_api_version
from backend.database import engine
from backend.instagram_integration import (
    REQUEST_TIMEOUT_SECONDS,
    _json_response,
    _valid_token,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/instagram/webhook", tags=["instagram-webhook"])


def _comment_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract comment details from Instagram webhook changes."""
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
            if (
                not isinstance(change, dict)
                or change.get("field") != "comments"
            ):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            media = value.get("media")
            events.append({
                "instagram_account_id": entry.get("id"),
                "comment_id": value.get("id"),
                "comment_text": value.get("text"),
                "media_id": (
                    media.get("id") if isinstance(media, dict) else None
                ),
            })

    return events


@router.get("")
def verify_instagram_webhook(request: Request) -> PlainTextResponse:
    """Verify Meta's webhook subscription with the configured token."""
    query = request.query_params
    expected_token = os.getenv("META_WEBHOOK_VERIFY_TOKEN")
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
        detail="Instagram webhook verification failed",
    )


@router.post("")
async def receive_instagram_webhook(
    request: Request,
) -> dict[str, Any]:
    """Log Instagram comment events and acknowledge webhook delivery."""
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail="Invalid Instagram webhook JSON payload",
        ) from error

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid Instagram webhook payload",
        )

    events = _comment_events(payload)
    for event in events:
        comment_id = event.get("comment_id")
        if not comment_id:
            logger.warning("Instagram comment has no comment ID; skipped")
            continue

        # Claim this comment before generating or sending any reply.
        with engine.begin() as connection:
            claimed_id = connection.execute(
                text(
                    "INSERT INTO public.instagram_processed_comments "
                    "(comment_id, status) VALUES (:comment_id, 'processing') "
                    "ON CONFLICT (comment_id) DO NOTHING "
                    "RETURNING comment_id"
                ),
                {"comment_id": str(comment_id)},
            ).scalar_one_or_none()

        if claimed_id is None:
            logger.info(
                "Duplicate Instagram comment skipped: comment_id=%s",
                comment_id,
            )
            continue
        logger.info(
            "Instagram comment received: account_id=%s comment_id=%s "
            "media_id=%s text=%s",
            event["instagram_account_id"],
            event["comment_id"],
            event["media_id"],
            event["comment_text"],
        )

        media_id = event["media_id"]
        if not media_id:
            logger.info(
                "Instagram comment has no media ID; product lookup skipped"
            )
            continue

        statement = text(
            "SELECT p.product_name, p.selling_price "
            "FROM public.social_media_posts AS s "
            "JOIN public.products AS p ON p.product_id = s.product_id "
            "WHERE s.platform = 'Instagram' "
            "AND s.external_post_id = :media_id "
            "AND s.status = 1"
        )
        with engine.connect() as connection:
            product = connection.execute(
                statement,
                {"media_id": str(media_id)},
            ).mappings().first()

        if product is None:
            logger.info(
                "No CRM product mapped to Instagram media_id=%s",
                media_id,
            )
            continue

        raw_price = product["selling_price"]
        price = str(raw_price) if raw_price is not None else "Not available"
        comment_text = event["comment_text"]
        if not isinstance(comment_text, str) or not comment_text.strip():
            logger.info(
                "Instagram comment has no text; AI reply generation skipped "
                "for comment_id=%s",
                event["comment_id"],
            )
            continue

        account_id = event["instagram_account_id"]
        if not account_id:
            logger.info(
                "Instagram comment has no account ID; reply skipped "
                "for comment_id=%s",
                event["comment_id"],
            )
            continue

        account_statement = text(
            "SELECT social_account_id, external_account_id, "
            "access_token_encrypted, token_expires_at, granted_scopes "
            "FROM public.social_accounts "
            "WHERE platform = 'Instagram' AND status = 1 "
            "AND external_account_id = :external_account_id"
        )
        with engine.connect() as connection:
            account = connection.execute(
                account_statement,
                {"external_account_id": str(account_id)},
            ).mappings().first()

        if account is None:
            logger.warning(
                "No active Instagram connection found for account_id=%s; "
                "reply skipped",
                account_id,
            )
            continue

        try:
            reply = await asyncio.to_thread(
                generate_product_reply,
                str(product["product_name"]),
                price,
                comment_text,
            )
        except requests.RequestException:
            logger.error(
                "AI reply generation failed for Instagram comment_id=%s",
                event["comment_id"],
            )
            continue
        except (KeyError, ValueError, TypeError, RuntimeError) as error:
            logger.error(
                "AI reply generation failed for Instagram comment_id=%s "
                "(error_type=%s)",
                event["comment_id"],
                type(error).__name__,
            )
            continue

        try:
            token = await asyncio.to_thread(_valid_token, account)
            version = meta_graph_api_version().removeprefix("v")
            response = await asyncio.to_thread(
                requests.post,
                f"https://graph.instagram.com/v{version}/"
                f"{event['comment_id']}/replies",
                data={"message": reply, "access_token": token},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            _json_response(response)
        except HTTPException as error:
            logger.error(
                "Instagram comment reply failed for comment_id=%s "
                "(error_type=%s)",
                event["comment_id"],
                type(error).__name__,
            )
            continue
        except requests.RequestException as error:
            logger.error(
                "Instagram comment reply failed for comment_id=%s "
                "(error_type=%s)",
                event["comment_id"],
                type(error).__name__,
            )
            continue
        except (RuntimeError, ValueError, TypeError) as error:
            logger.error(
                "Instagram comment reply failed for comment_id=%s "
                "(error_type=%s)",
                event["comment_id"],
                type(error).__name__,
            )
            continue

        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'sent' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )

        logger.info(
            "Instagram comment reply sent for comment_id=%s",
            event["comment_id"],
        )

    return {"received": True, "comment_events": len(events)}
