import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse
import requests
from sqlalchemy import text

from backend.ai_service import generate_product_reply
from backend.config import meta_graph_api_version
from backend.database import engine
from backend.facebook_integration import get_connected_facebook_page
from backend.token_encryption import decrypt_facebook_token


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/facebook/webhook", tags=["facebook-webhook"])
REQUEST_TIMEOUT_SECONDS = 20
MAX_REPLY_ATTEMPTS = 2
MAX_RETRY_AFTER_SECONDS = 30
FACEBOOK_SIGNATURE_PATTERN = re.compile(r"sha256=[0-9a-f]{64}")


def verify_facebook_signature(
    payload_bytes: bytes,
    signature_header: str | None,
    secret: str | None = None,
) -> bool:
    """Authenticate incoming webhook requests using Meta's X-Hub-Signature-256."""
    configured_secret = (
        secret
        or os.getenv("FACEBOOK_APP_SECRET")
        or os.getenv("META_APP_SECRET")
    )
    if not configured_secret:
        return False
    if not signature_header or not FACEBOOK_SIGNATURE_PATTERN.fullmatch(
        signature_header
    ):
        return False

    expected_hash = signature_header.removeprefix("sha256=")
    computed_hash = hmac.new(
        configured_secret.encode("utf-8"),
        payload_bytes,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(computed_hash, expected_hash)


def _facebook_comment_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if payload.get("object") != "page":
        return []

    events: list[dict[str, Any]] = []
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return events

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("id") or "").strip()
        if not page_id:
            continue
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


def _set_processed_comment_status(
    comment_id: str,
    status: str,
    db_engine: Any = None,
) -> None:
    active_engine = db_engine or engine
    with active_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.facebook_processed_comments "
                "SET status = :status WHERE comment_id = :comment_id"
            ),
            {"comment_id": comment_id, "status": status},
        )


class FacebookGraphAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        http_status: int | None = None,
        graph_error_code: int | None = None,
        graph_error_subcode: int | None = None,
        graph_error_type: str | None = None,
    ):
        super().__init__(message)
        self.http_status = http_status
        self.graph_error_code = graph_error_code
        self.graph_error_subcode = graph_error_subcode
        self.graph_error_type = graph_error_type


class FacebookReplyOutcomeUnknown(FacebookGraphAPIError):
    """The Graph API may have accepted a reply but did not confirm the result."""


def _safe_graph_error_code(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{1,10}", value):
        return int(value)
    return None


def _facebook_graph_error_details(
    response: requests.Response,
    payload: Any = None,
) -> dict[str, int | str | None]:
    if payload is None:
        try:
            payload = response.json()
        except (AttributeError, ValueError):
            payload = None

    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        error = {}

    graph_error_type = error.get("type")
    if not isinstance(graph_error_type, str) or not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_]{0,63}",
        graph_error_type,
    ):
        graph_error_type = None

    http_status = getattr(response, "status_code", None)
    if not isinstance(http_status, int) or isinstance(http_status, bool):
        http_status = None

    return {
        "http_status": http_status,
        "graph_error_code": _safe_graph_error_code(error.get("code")),
        "graph_error_subcode": _safe_graph_error_code(
            error.get("error_subcode")
        ),
        "graph_error_type": graph_error_type,
    }


def _retry_after_seconds(response: requests.Response) -> float | None:
    value = getattr(response, "headers", {}).get("Retry-After")
    if value is None:
        return 1.0
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(seconds)
        or seconds < 0
        or seconds > MAX_RETRY_AFTER_SECONDS
    ):
        return None
    return seconds


def _post_facebook_comment_reply(
    comment_id: str,
    message: str,
    author_id: str,
    access_token: str,
    version: str,
) -> dict[str, Any]:
    url = f"https://graph.facebook.com/v{version}/{comment_id}/comments"
    reply_message = f"{message} @[{author_id}]"
    for attempt in range(MAX_REPLY_ATTEMPTS):
        try:
            response = requests.post(
                url,
                data={
                    "message": reply_message,
                    "access_token": access_token,
                },
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except requests.ConnectTimeout as error:
            if attempt + 1 < MAX_REPLY_ATTEMPTS:
                continue
            raise RuntimeError(
                "Facebook connection timed out before the request was sent"
            ) from error
        except requests.RequestException as error:
            raise FacebookReplyOutcomeUnknown(
                "Facebook reply outcome is unknown"
            ) from error

        if response.status_code == 429:
            retry_after = _retry_after_seconds(response)
            if retry_after is not None and attempt + 1 < MAX_REPLY_ATTEMPTS:
                time.sleep(retry_after)
                continue
            raise FacebookGraphAPIError(
                "Facebook rate limit prevented the reply",
                **_facebook_graph_error_details(response),
            )

        if response.status_code >= 500 or response.status_code == 408:
            raise FacebookReplyOutcomeUnknown(
                "Facebook reply outcome is unknown",
                **_facebook_graph_error_details(response),
            )
        if not response.ok:
            raise FacebookGraphAPIError(
                "Facebook rejected the comment reply",
                **_facebook_graph_error_details(response),
            )

        try:
            data = response.json()
        except ValueError as error:
            raise FacebookReplyOutcomeUnknown(
                "Facebook returned an unusable reply result",
                **_facebook_graph_error_details(response),
            ) from error
        if not isinstance(data, dict) or "error" in data:
            raise FacebookGraphAPIError(
                "Facebook rejected the comment reply",
                **_facebook_graph_error_details(response, payload=data),
            )
        if not data.get("id"):
            raise FacebookReplyOutcomeUnknown(
                "Facebook did not confirm the reply ID",
                **_facebook_graph_error_details(response, payload=data),
            )
        return data

    raise RuntimeError("Facebook comment reply was not sent")


async def process_facebook_comment(event: dict[str, Any]) -> None:
    comment_id = event.get("comment_id")
    if not comment_id:
        return

    event_page_id = str(event.get("page_id") or "").strip()
    connected_page = get_connected_facebook_page(
        page_id=event_page_id,
        db_engine=engine,
    )
    if not connected_page:
        logger.info(
            "Skipping Facebook comment for inactive or unconnected Page "
            "(comment_id=%s)",
            comment_id,
        )
        _set_processed_comment_status(str(comment_id), "skipped")
        return
    token, connected_page_id, social_account_id = connected_page
    if connected_page_id != event_page_id:
        _set_processed_comment_status(str(comment_id), "skipped")
        return

    post_id = event.get("post_id")
    if not post_id:
        _set_processed_comment_status(str(comment_id), "skipped")
        return

    post_id = str(post_id)
    alt_post_id = (
        post_id.split("_", 1)[1]
        if "_" in post_id
        else f"{event_page_id}_{post_id}"
    )
    statement = text(
        "SELECT p.product_name, p.selling_price, s.social_account_id, s.external_post_id "
        "FROM public.social_media_posts AS s "
        "JOIN public.products AS p ON p.product_id = s.product_id "
        "WHERE s.platform = 'Facebook' "
        "AND s.status = 1 "
        "AND (s.social_account_id = :social_account_id "
        "OR s.social_account_id IS NULL) "
        "AND (s.external_post_id = :post_id OR s.external_post_id = :alt_post_id) "
        "ORDER BY CASE WHEN s.social_account_id = :social_account_id "
        "THEN 0 ELSE 1 END, s.social_post_id DESC LIMIT 1"
    )
    with engine.connect() as connection:
        product = connection.execute(
            statement,
            {
                "post_id": post_id,
                "alt_post_id": alt_post_id,
                "social_account_id": social_account_id,
            },
        ).mappings().first()

    if product is None:
        logger.info(
            "No active Facebook product mapping for comment_id=%s",
            comment_id,
        )
        _set_processed_comment_status(str(comment_id), "skipped")
        return

    raw_price = product["selling_price"]
    price = str(raw_price) if raw_price is not None else "Not available"
    comment_text = event.get("comment_text")
    if not isinstance(comment_text, str) or not comment_text.strip():
        _set_processed_comment_status(str(comment_id), "skipped")
        return

    from_id = event.get("from_id")
    if from_id and str(from_id) == event_page_id:
        _set_processed_comment_status(str(comment_id), "skipped")
        return
    if not isinstance(from_id, str) or re.fullmatch(r"[0-9]+", from_id) is None:
        logger.info(
            "Skipping Facebook comment without a valid commenter Page-scoped ID "
            "(comment_id=%s)",
            comment_id,
        )
        _set_processed_comment_status(str(comment_id), "skipped")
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
            "AI reply generation failed for Facebook comment_id=%s "
            "(error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        _set_processed_comment_status(str(comment_id), "failed")
        return

    try:
        version = meta_graph_api_version().removeprefix("v")
        data = await asyncio.to_thread(
            _post_facebook_comment_reply,
            str(comment_id),
            reply,
            from_id,
            token,
            version,
        )
    except FacebookReplyOutcomeUnknown as error:
        logger.warning(
            "Facebook reply outcome is unknown for comment_id=%s "
            "(error_type=%s, http_status=%s, graph_error_code=%s, "
            "graph_error_subcode=%s, graph_error_type=%s); "
            "automatic retry suppressed",
            comment_id,
            type(error).__name__,
            error.http_status,
            error.graph_error_code,
            error.graph_error_subcode,
            error.graph_error_type,
        )
        _set_processed_comment_status(str(comment_id), "unknown")
        return
    except FacebookGraphAPIError as error:
        logger.error(
            "Facebook comment reply rejected for comment_id=%s "
            "(error_type=%s, http_status=%s, graph_error_code=%s, "
            "graph_error_subcode=%s, graph_error_type=%s)",
            comment_id,
            type(error).__name__,
            error.http_status,
            error.graph_error_code,
            error.graph_error_subcode,
            error.graph_error_type,
        )
        _set_processed_comment_status(str(comment_id), "failed")
        return
    except Exception as error:
        logger.error(
            "Facebook comment reply failed for comment_id=%s (error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        _set_processed_comment_status(str(comment_id), "failed")
        return

    reply_comment_id = data["id"]
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.facebook_processed_comments "
                "SET status = 'replied' WHERE comment_id = :comment_id"
            ),
            {"comment_id": str(comment_id)},
        )
        connection.execute(
            text(
                "INSERT INTO public.facebook_processed_comments "
                "(comment_id, status) VALUES (:comment_id, 'skipped') "
                "ON CONFLICT (comment_id) DO NOTHING"
            ),
            {"comment_id": str(reply_comment_id)},
        )


def handle_facebook_feed_comments(
    payload: dict[str, Any],
    background_tasks: BackgroundTasks,
    db_engine=None,
) -> int:
    events = _facebook_comment_events(payload)
    active_engine = db_engine or engine

    enqueued_count = 0
    for event in events:
        comment_id = event.get("comment_id")
        if not comment_id:
            continue

        event_page_id = str(event.get("page_id") or "").strip()
        connected_page = get_connected_facebook_page(
            page_id=event_page_id,
            db_engine=active_engine,
        )
        if not connected_page:
            logger.info(
                "Ignoring Facebook comment from inactive or unconnected Page "
                "(comment_id=%s)",
                comment_id,
            )
            continue

        with active_engine.begin() as connection:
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
        if from_id and str(from_id) == event_page_id:
            _set_processed_comment_status(
                str(comment_id),
                "skipped",
                db_engine=active_engine,
            )
            continue

        background_tasks.add_task(process_facebook_comment, event)
        enqueued_count += 1

    return enqueued_count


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
    raw_body = await request.body()
    signature_header = (
        request.headers.get("x-hub-signature-256")
        or request.headers.get("X-Hub-Signature-256")
    )
    if not verify_facebook_signature(raw_body, signature_header):
        logger.warning("Facebook webhook signature authentication failed")
        raise HTTPException(
            status_code=403,
            detail="Invalid Facebook webhook signature",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (ValueError, UnicodeDecodeError) as error:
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
