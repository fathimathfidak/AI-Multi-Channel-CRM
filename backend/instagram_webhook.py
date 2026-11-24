
"""Receive and log Instagram Business Login comment webhook events."""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse
import requests
from sqlalchemy import text

from backend.ai_service import generate_product_reply
from backend.config import meta_app_secret, meta_graph_api_version
from backend.database import engine
from backend.instagram_integration import (
    REQUEST_TIMEOUT_SECONDS,
    _json_response,
    _valid_token,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/instagram/webhook", tags=["instagram-webhook"])
META_SIGNATURE_PATTERN = re.compile(r"sha256=[0-9a-f]{64}")
DIAGNOSTIC_LABELS = {
    "comments",
    "instagram",
    "live_comments",
    "message_edit",
    "message_reactions",
    "messages",
    "messaging_handover",
    "messaging_referral",
    "mentions",
    "page",
    "story_insights",
    "user",
}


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


def _entry_id_state(account_id: Any) -> str:
    if account_id is None:
        return "missing"
    if isinstance(account_id, str):
        account_id = account_id.strip()
        if not account_id:
            return "missing"
    if str(account_id) == "0":
        return "zero"
    return "nonzero"


def _diagnostic_label(value: Any) -> str:
    if isinstance(value, str) and value in DIAGNOSTIC_LABELS:
        return value
    return "other"


def _log_webhook_diagnostic(
    request_id: str,
    event_index: int,
    stage: str,
    **fields: str | int,
) -> None:
    details = " ".join(
        f"{name}={value}" for name, value in fields.items()
    )
    logger.warning(
        "Instagram webhook diagnostic request_id=%s event_index=%d "
        "stage=%s %s",
        request_id,
        event_index,
        stage,
        details,
    )


def _webhook_diagnostic_shape(
    payload: dict[str, Any],
) -> tuple[str, int, int, str]:
    object_value = payload.get("object")
    object_type = (
        "missing" if object_value is None else _diagnostic_label(object_value)
    )
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return object_type, 0, 0, "none"

    change_count = 0
    fields: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        change_count += len(changes)
        for change in changes:
            field = change.get("field") if isinstance(change, dict) else None
            fields.add(_diagnostic_label(field))

    return (
        object_type,
        len(entries),
        change_count,
        ",".join(sorted(fields)) or "none",
    )


def _comment_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract comment details from Instagram webhook changes."""
    events: list[dict[str, Any]] = []
    if payload.get("object") != "instagram":
        return events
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
            from_data = value.get("from")
            from_dict = from_data if isinstance(from_data, dict) else {}
            events.append({
                "instagram_account_id": entry.get("id"),
                "comment_id": value.get("id"),
                "comment_text": value.get("text"),
                "from_id": from_dict.get("id"),
                "from_username": from_dict.get("username"),
                "author_id": from_dict.get("id"),
                "media_id": (
                    media.get("id") if isinstance(media, dict) else None
                ),
            })

    return events


def _set_comment_status(comment_id: str, status: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.instagram_processed_comments "
                "SET status = :status, updated_at = CURRENT_TIMESTAMP "
                "WHERE comment_id = :comment_id"
            ),
            {"comment_id": comment_id, "status": status},
        )


def _active_instagram_account(account_id: Any) -> Any | None:
    if _entry_id_state(account_id) != "nonzero":
        return None

    account_statement = text(
        "SELECT social_account_id, external_account_id, username, "
        "access_token_encrypted, token_expires_at, granted_scopes "
        "FROM public.social_accounts "
        "WHERE platform = 'Instagram' AND status = 1 "
        "AND external_account_id = :external_account_id"
    )
    with engine.connect() as connection:
        return connection.execute(
            account_statement,
            {"external_account_id": str(account_id)},
        ).mappings().first()


def _claim_comment_for_active_account(
    account_id: Any,
    comment_id: str,
) -> tuple[bool, bool]:
    account_statement = text(
        "SELECT social_account_id, external_account_id, username, "
        "access_token_encrypted, token_expires_at, granted_scopes "
        "FROM public.social_accounts "
        "WHERE platform = 'Instagram' AND status = 1 "
        "AND external_account_id = :external_account_id "
        "FOR SHARE"
    )
    with engine.begin() as connection:
        account = connection.execute(
            account_statement,
            {"external_account_id": str(account_id)},
        ).mappings().first()
        if account is None:
            return False, False

        claimed_id = connection.execute(
            text(
                "INSERT INTO public.instagram_processed_comments "
                "(comment_id, status) VALUES (:comment_id, 'processing') "
                "ON CONFLICT (comment_id) DO NOTHING "
                "RETURNING comment_id"
            ),
            {"comment_id": comment_id},
        ).scalar_one_or_none()

    return True, claimed_id is not None


async def _process_claimed_comment(
    event: dict[str, Any],
    comment_id: str,
    request_id: str,
    event_index: int,
) -> None:
    def skip(reason: str) -> None:
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "worker",
            result="skipped",
            reason=reason,
        )
        _set_comment_status(comment_id, "skipped")

    media_id = event["media_id"]
    if not media_id:
        skip("missing_media_id")
        return

    comment_text = event["comment_text"]
    if not isinstance(comment_text, str) or not comment_text.strip():
        skip("missing_text")
        return

    account_id = event["instagram_account_id"]
    account = _active_instagram_account(account_id)

    _log_webhook_diagnostic(
        request_id,
        event_index,
        "account_lookup",
        entry_id_state=_entry_id_state(account_id),
        account_match=(
            "true"
            if account is not None
            else (
                "not_checked"
                if _entry_id_state(account_id) != "nonzero"
                else "false"
            )
        ),
    )
    if account is None:
        skip(
            "missing_account_id"
            if _entry_id_state(account_id) != "nonzero"
            else "account_not_matched"
        )
        return

    author_id = event.get("author_id") or event.get("from_id")
    from_username = event.get("from_username")
    is_self_comment = (
        (
            author_id is not None
            and str(author_id) == str(account["external_account_id"])
        )
        or (
            from_username
            and account.get("username")
            and str(from_username).strip().casefold()
            == str(account["username"]).strip().casefold()
        )
    )
    _log_webhook_diagnostic(
        request_id,
        event_index,
        "self_comment",
        self_comment_check="true" if is_self_comment else "false",
    )
    if is_self_comment:
        skip("own_account_comment")
        return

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

    _log_webhook_diagnostic(
        request_id,
        event_index,
        "product_mapping",
        product_match="true" if product is not None else "false",
    )
    if product is None:
        skip("product_not_matched")
        return

    raw_price = product["selling_price"]
    price = str(raw_price) if raw_price is not None else "Not available"
    _log_webhook_diagnostic(
        request_id,
        event_index,
        "ai",
        ai_result="started",
    )
    try:
        reply = await asyncio.to_thread(
            generate_product_reply,
            str(product["product_name"]),
            price,
            comment_text,
        )
    except requests.RequestException:
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "ai",
            ai_result="failed",
        )
        _set_comment_status(comment_id, "failed")
        return
    except (KeyError, ValueError, TypeError, RuntimeError):
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "ai",
            ai_result="failed",
        )
        _set_comment_status(comment_id, "failed")
        return

    _log_webhook_diagnostic(
        request_id,
        event_index,
        "ai",
        ai_result="success",
    )

    try:
        token = await asyncio.to_thread(_valid_token, account)
        version = meta_graph_api_version().removeprefix("v")
    except (HTTPException, RuntimeError, ValueError, TypeError):
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "public_reply",
            http_status="not_sent",
            result="preparation_failed",
        )
        _set_comment_status(comment_id, "failed")
        return

    try:
        response = await asyncio.to_thread(
            requests.post,
            f"https://graph.instagram.com/v{version}/"
            f"{comment_id}/replies",
            data={"message": reply, "access_token": token},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "public_reply",
            http_status="unavailable",
            result="unknown",
        )
        _set_comment_status(comment_id, "unknown")
        return

    _log_webhook_diagnostic(
        request_id,
        event_index,
        "public_reply",
        http_status=response.status_code,
    )
    try:
        reply_result = _json_response(response)
    except (RuntimeError, ValueError, TypeError):
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "public_reply",
            result="failed",
        )
        _set_comment_status(comment_id, "failed")
        return

    _set_comment_status(comment_id, "replied")

    # Mark the reply generated by this integration as self-authored.
    reply_comment_id = (
        reply_result.get("id") if isinstance(reply_result, dict) else None
    )
    if reply_comment_id:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO public.instagram_processed_comments "
                    "(comment_id, status) VALUES (:comment_id, 'self') "
                    "ON CONFLICT (comment_id) DO NOTHING"
                ),
                {"comment_id": str(reply_comment_id)},
            )

    _log_webhook_diagnostic(
        request_id,
        event_index,
        "public_reply",
        result="success",
    )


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
    if query.get("hub.mode") != "subscribe":
        reason = "invalid_mode"
    elif not expected_token:
        reason = "not_configured"
    elif query.get("hub.verify_token") != expected_token:
        reason = "verify_token_mismatch"
    else:
        reason = "missing_challenge"
    logger.warning(
        "Instagram webhook verification rejected (reason=%s)",
        reason,
    )
    raise HTTPException(
        status_code=403,
        detail="Instagram webhook verification failed",
    )


async def process_instagram_comment(event: dict[str, Any]) -> None:
    comment_id = event.get("comment_id")
    if not comment_id:
        return

    media_id = event.get("media_id")
    if not media_id:
        logger.info(
            "Instagram comment has no media ID; product lookup skipped"
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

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
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    raw_price = product["selling_price"]
    price = str(raw_price) if raw_price is not None else "Not available"
    comment_text = event.get("comment_text")
    if not isinstance(comment_text, str) or not comment_text.strip():
        logger.info(
            "Instagram comment has no text; AI reply generation skipped "
            "for comment_id=%s",
            comment_id,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    account_id = event.get("instagram_account_id")
    if not account_id:
        logger.info(
            "Instagram comment has no account ID; reply skipped "
            "for comment_id=%s",
            comment_id,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    account_statement = text(
        "SELECT social_account_id, external_account_id, username, "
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
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'skipped' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    from_id = event.get("from_id")
    if (
        (from_id and str(from_id) == str(account["external_account_id"]))
        or (
            event.get("from_username")
            and account.get("username")
            and str(event["from_username"]).strip().casefold()
            == str(account["username"]).strip().casefold()
        )
    ):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'self' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        logger.info(
            "Self-authored Instagram comment skipped: comment_id=%s",
            comment_id,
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
            "AI reply generation failed for Instagram comment_id=%s "
            "(error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'failed' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    try:
        token = await asyncio.to_thread(_valid_token, account)
        version = meta_graph_api_version().removeprefix("v")
        response = await asyncio.to_thread(
            requests.post,
            f"https://graph.instagram.com/v{version}/"
            f"{comment_id}/replies",
            data={"message": reply, "access_token": token},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        reply_result = _json_response(response)
    except Exception as error:
        logger.error(
            "Instagram comment reply failed for comment_id=%s "
            "(error_type=%s)",
            comment_id,
            type(error).__name__,
        )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.instagram_processed_comments "
                    "SET status = 'failed' WHERE comment_id = :comment_id"
                ),
                {"comment_id": str(comment_id)},
            )
        return

    reply_comment_id = (
        reply_result.get("id") if isinstance(reply_result, dict) else None
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.instagram_processed_comments "
                "SET status = 'sent' WHERE comment_id = :comment_id"
            ),
            {"comment_id": str(comment_id)},
        )
        if reply_comment_id:
            connection.execute(
                text(
                    "INSERT INTO public.instagram_processed_comments "
                    "(comment_id, status) VALUES (:comment_id, 'self') "
                    "ON CONFLICT (comment_id) DO NOTHING"
                ),
                {"comment_id": str(reply_comment_id)},
            )

    logger.info(
        "Instagram comment reply sent for comment_id=%s",
        comment_id,
    )


@router.post("")
async def receive_instagram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Process Instagram comment events and acknowledge webhook delivery."""
    try:
        app_secret = meta_app_secret()
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Instagram webhook signature verification "
                "is not configured"
            ),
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
            "Instagram webhook signature rejected (reason=%s)",
            failure_reason,
        )
        raise HTTPException(
            status_code=401,
            detail="Invalid Instagram webhook signature",
        )

    try:
        payload = json.loads(body)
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

    request_id = uuid.uuid4().hex
    object_type, entry_count, change_count, field_names = (
        _webhook_diagnostic_shape(payload)
    )
    events = _comment_events(payload)
    _log_webhook_diagnostic(
        request_id,
        0,
        "request",
        object_type=object_type,
        entries=entry_count,
        changes=change_count,
        fields=field_names,
        comment_events=len(events),
    )
    entries = payload.get("entry")
    if isinstance(entries, list):
        for entry_index, entry in enumerate(entries, start=1):
            account_id = entry.get("id") if isinstance(entry, dict) else None
            _log_webhook_diagnostic(
                request_id,
                0,
                "entry",
                entry_index=entry_index,
                entry_id_state=_entry_id_state(account_id),
            )

    for event_index, event in enumerate(events, start=1):
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "event",
            entry_id_state=_entry_id_state(
                event.get("instagram_account_id")
            ),
        )
        comment_id = event.get("comment_id")
        if not comment_id:
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "claim",
                claim_result="missing_comment_id",
                worker_scheduled="false",
            )
            continue

        account_id = event.get("instagram_account_id")
        entry_id_state = _entry_id_state(account_id)
        if entry_id_state != "nonzero":
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "account_validation",
                entry_id_state=entry_id_state,
                account_match="not_checked",
            )
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "claim",
                claim_result="invalid_account_id",
                worker_scheduled="false",
            )
            continue

        account_matched, claimed = _claim_comment_for_active_account(
            account_id,
            str(comment_id),
        )
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "account_validation",
            entry_id_state=entry_id_state,
            account_match="true" if account_matched else "false",
        )
        if not account_matched:
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "claim",
                claim_result="account_not_matched",
                worker_scheduled="false",
            )
            continue

        if not claimed:
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "claim",
                claim_result="duplicate",
                worker_scheduled="false",
            )
            continue

        _log_webhook_diagnostic(
            request_id,
            event_index,
            "claim",
            claim_result="claimed",
        )

        # Skip comments authored by the connected Instagram account.
        from_id = event.get("from_id")
        account_id = event.get("instagram_account_id")
        is_self_comment = bool(
            from_id and account_id and str(from_id) == str(account_id)
        )
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "self_comment",
            self_comment_check="true" if is_self_comment else "false",
        )
        if is_self_comment:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE public.instagram_processed_comments "
                        "SET status = 'self' WHERE comment_id = :comment_id"
                    ),
                    {"comment_id": str(comment_id)},
                )
            _log_webhook_diagnostic(
                request_id,
                event_index,
                "dispatch",
                worker_scheduled="false",
            )
            continue

        # Keep webhook acknowledgement fast; process the claimed comment
        # in FastAPI's background task after the response is returned.
        background_tasks.add_task(
            _process_claimed_comment,
            event,
            str(comment_id),
            request_id,
            event_index,
        )
        _log_webhook_diagnostic(
            request_id,
            event_index,
            "dispatch",
            worker_scheduled="true",
        )

    return {"received": True, "comment_events": len(events)}
