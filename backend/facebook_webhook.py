import asyncio
import logging
import os
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse
import requests
from sqlalchemy import text

from backend.ai_service import generate_product_reply
from backend.config import meta_graph_api_version
from backend.database import engine


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/facebook/webhook", tags=["facebook-webhook"])


def _facebook_comment_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return events

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("id") or "")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            continue

        for change in changes:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "feed":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue

            item = value.get("item")
            verb = value.get("verb")
            comment_id = value.get("comment_id")

            if verb not in (None, "add"):
                continue
            if item is not None and item != "comment":
                continue
            if not comment_id:
                continue

            from_data = value.get("from")
            from_dict = from_data if isinstance(from_data, dict) else {}
            post_id = value.get("post_id") or value.get("parent_id")

            events.append({
                "page_id": page_id,
                "comment_id": str(comment_id),
                "post_id": str(post_id) if post_id else None,
                "comment_text": value.get("message"),
                "from_id": str(from_dict.get("id")) if from_dict.get("id") else None,
                "from_name": from_dict.get("name"),
            })

    return events


async def process_facebook_comment(event: dict[str, Any]) -> None:
    comment_id = event.get("comment_id")
    if not comment_id:
        return

    post_id = event.get("post_id")
    if not post_id:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    alt_post_id = (
        post_id.split("_", 1)[1]
        if "_" in str(post_id)
        else f"{event.get('page_id')}_{post_id}"
    )

    statement = text(
        "SELECT p.product_name, p.selling_price "
        "FROM public.social_media_posts AS s "
        "JOIN public.products AS p ON p.product_id = s.product_id "
        "WHERE s.platform = 'Facebook' "
        "AND s.status = 1 "
        "AND (s.external_post_id = :post_id OR s.external_post_id = :alt_post_id)"
    )
    with engine.connect() as connection:
        product = connection.execute(
            statement,
            {"post_id": str(post_id), "alt_post_id": str(alt_post_id)},
        ).mappings().first()

    if product is None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    raw_price = product["selling_price"]
    price = str(raw_price) if raw_price is not None else "Not available"
    comment_text = event.get("comment_text")
    if not isinstance(comment_text, str) or not comment_text.strip():
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    from_id = event.get("from_id")
    page_id = event.get("page_id")
    configured_page_id = os.getenv("META_PAGE_ID")
    if from_id and (
        (page_id and str(from_id) == str(page_id))
        or (configured_page_id and str(from_id) == str(configured_page_id))
    ):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'self' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    try:
        reply = await asyncio.to_thread(
            generate_product_reply,
            str(product["product_name"]),
            price,
            comment_text,
        )
    except Exception as error:
        logger.error(
            "AI reply generation failed for Facebook comment_id=%s (error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'failed' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    token = os.getenv("META_PAGE_ACCESS_TOKEN")
    if not token:
        logger.error("META_PAGE_ACCESS_TOKEN not configured")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'failed' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    try:
        version = meta_graph_api_version().removeprefix("v")
        response = await asyncio.to_thread(
            requests.post,
            f"https://graph.facebook.com/v{version}/{comment_id}/comments",
            data={"message": reply, "access_token": token},
            timeout=20,
        )
        data = response.json() if response.content else {}
        if not response.ok or not isinstance(data, dict) or "error" in data:
            raise RuntimeError(f"Facebook Graph API error: {data.get('error')}")
    except Exception as error:
        logger.error(
            "Facebook comment reply failed for comment_id=%s (error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.facebook_processed_comments "
                    "SET status = 'failed' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    reply_comment_id = data.get("id") if isinstance(data, dict) else None
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.facebook_processed_comments "
                "SET status = 'sent' WHERE comment_id = :comment_id"
            ),
            {"comment_id": str(comment_id)},
        )
        if reply_comment_id:
            connection.execute(
                text(
                    "INSERT INTO public.facebook_processed_comments "
                    "(comment_id, status) VALUES (:comment_id, 'self') "
                    "ON CONFLICT (comment_id) DO NOTHING"
                ),
                {"comment_id": str(reply_comment_id)},
            )


def handle_facebook_feed_comments(
    payload: dict[str, Any],
    background_tasks: BackgroundTasks,
) -> int:
    events = _facebook_comment_events(payload)
    for event in events:
        comment_id = event.get("comment_id")
        if not comment_id:
            continue

        with engine.begin() as connection:
            claimed_id = connection.execute(
                text(
                    "INSERT INTO public.facebook_processed_comments "
                    "(comment_id, status) VALUES (:comment_id, 'processing') "
                    "ON CONFLICT (comment_id) DO NOTHING "
                    "RETURNING comment_id"
                ),
                {"comment_id": str(comment_id)},
            ).scalar_one_or_none()

        if claimed_id is None:
            continue

        from_id = event.get("from_id")
        page_id = event.get("page_id")
        configured_page_id = os.getenv("META_PAGE_ID")
        if from_id and (
            (page_id and str(from_id) == str(page_id))
            or (configured_page_id and str(from_id) == str(configured_page_id))
        ):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE public.facebook_processed_comments "
                        "SET status = 'self' WHERE comment_id = :comment_id"
                    ),
                    {"comment_id": str(comment_id)},
                )
            continue

        background_tasks.add_task(process_facebook_comment, event)

    return len(events)


@router.get("")
def verify_facebook_webhook(request: Request) -> PlainTextResponse:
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
        detail="Facebook webhook verification failed",
    )


@router.post("")
async def receive_facebook_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail="Invalid Facebook webhook JSON payload",
        ) from error

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid Facebook webhook payload",
        )

    count = handle_facebook_feed_comments(payload, background_tasks)
    return {"received": True, "comment_events": count}
