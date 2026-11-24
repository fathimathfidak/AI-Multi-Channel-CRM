"""Approval-gated Meta Embedded Signup v5 and coexistence synchronization."""

import hashlib
import json
import logging
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
import requests
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import admin_user
from backend.config import (
    meta_app_id,
    meta_app_secret,
    whatsapp_coexistence_outbound_enabled,
    whatsapp_coexistence_sync_enabled,
    whatsapp_embedded_signup_config_id,
    whatsapp_embedded_signup_enabled,
    whatsapp_embedded_signup_graph_api_version,
    whatsapp_expected_coexistence_phone,
)
from backend.database import engine
from backend.whatsapp_connections import (
    WhatsAppConnectionConflict,
    activate_coexistence_connection,
    connection_access_token,
    connection_for_phone_number_id,
    register_connection,
    connection_settings,
)
from backend.token_encryption import (
    validate_whatsapp_token_encryption_configuration,
)
from backend.whatsapp_phone import canonicalize_phone


router = APIRouter(
    prefix="/admin/settings/integrations/whatsapp",
    tags=["whatsapp-embedded-signup"],
)
logger = logging.getLogger(__name__)

_META_ID_PATTERN = re.compile(r"[0-9]{1,64}", re.ASCII)
_COEXISTENCE_FIELDS = {
    "account_update",
    "history",
    "smb_app_state_sync",
    "smb_message_echoes",
}
_SYNC_TYPES = {
    "contacts": "smb_app_state_sync",
    "history": "history",
}
_REQUEST_TIMEOUT_SECONDS = 15


class EmbeddedSignupCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=4096)
    session_info: dict[str, Any]


class CoexistenceSyncConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_history_and_contacts: bool


class MetaRequestFailed(Exception):
    pass


def _feature_ready() -> bool:
    if not whatsapp_embedded_signup_enabled():
        return False
    if not (
        os.getenv("META_APP_ID")
        and os.getenv("META_APP_SECRET")
        and whatsapp_embedded_signup_config_id()
    ):
        return False
    try:
        whatsapp_embedded_signup_graph_api_version()
        whatsapp_expected_coexistence_phone()
        validate_whatsapp_token_encryption_configuration()
    except (RuntimeError, ValueError):
        return False
    try:
        with engine.connect() as db_connection:
            db_connection.execute(
                text(
                    """
                    SELECT connection_id, connection_type, meta_business_id,
                           coexistence_enabled, followups_enabled
                    FROM public.whatsapp_connections
                    LIMIT 0
                    """
                )
            )
            db_connection.execute(
                text(
                    """
                    SELECT sync_id, sync_type, request_id, status
                    FROM public.whatsapp_connection_sync_requests
                    LIMIT 0
                    """
                )
            )
            db_connection.execute(
                text(
                    """
                    SELECT event_id, field, event_fingerprint
                    FROM public.whatsapp_coexistence_webhook_events
                    LIMIT 0
                    """
                )
            )
    except SQLAlchemyError as error:
        logger.warning(
            "WhatsApp Embedded Signup readiness check failed "
            "(error_type=%s, sqlstate=%s)",
            type(error).__name__,
            getattr(getattr(error, "orig", None), "sqlstate", None),
        )
        return False
    return True


def _public_signup_config() -> dict[str, Any]:
    enabled = _feature_ready()
    return {
        "enabled": enabled,
        "manual_outbound_enabled": whatsapp_coexistence_outbound_enabled(),
        "app_id": meta_app_id() if enabled else None,
        "config_id": whatsapp_embedded_signup_config_id() if enabled else None,
        "graph_api_version": (
            whatsapp_embedded_signup_graph_api_version()
            if enabled
            else None
        ),
        "expected_phone_number": (
            whatsapp_expected_coexistence_phone() if enabled else None
        ),
        "protocol_version": "v5",
    }


def _require_enabled() -> None:
    if not _feature_ready():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "WhatsApp Embedded Signup is disabled or not fully configured"
            ),
        )


def _validate_session_info(session_info: dict[str, Any]) -> tuple[str, str, str]:
    if (
        session_info.get("type") != "WA_EMBEDDED_SIGNUP"
        or session_info.get("event") != "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING"
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Meta did not report a completed Business App onboarding",
        )

    data = session_info.get("data")
    if not isinstance(data, dict) or data.get("is_on_biz_app") is not True:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The completed signup is not a WhatsApp Business App connection",
        )

    phone_number_id = data.get("phone_number_id")
    account_ids = data.get("messaging_account_ids")
    business_id = data.get("business_id")
    if (
        not isinstance(phone_number_id, str)
        or _META_ID_PATTERN.fullmatch(phone_number_id) is None
        or not isinstance(account_ids, list)
        or len(account_ids) != 1
        or not isinstance(account_ids[0], str)
        or _META_ID_PATTERN.fullmatch(account_ids[0]) is None
        or not isinstance(business_id, str)
        or _META_ID_PATTERN.fullmatch(business_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Meta returned incomplete or unsupported v5 account details",
        )
    return phone_number_id, account_ids[0], business_id


def _meta_json(response: requests.Response) -> dict[str, Any]:
    if not response.ok:
        raise MetaRequestFailed
    try:
        payload = response.json()
    except ValueError as error:
        raise MetaRequestFailed from error
    if not isinstance(payload, dict) or payload.get("error"):
        raise MetaRequestFailed
    return payload


def _exchange_signup_code(code: str) -> str:
    version = whatsapp_embedded_signup_graph_api_version()
    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/oauth/access_token",
            params={
                "client_id": meta_app_id(),
                "client_secret": meta_app_secret(),
                "code": code,
            },
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise MetaRequestFailed from error
    payload = _meta_json(response)
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise MetaRequestFailed
    return access_token


def _verify_coexistence_number(
    *,
    access_token: str,
    phone_number_id: str,
    messaging_account_id: str,
) -> str:
    version = whatsapp_embedded_signup_graph_api_version()
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        phone_response = requests.get(
            f"https://graph.facebook.com/{version}/{phone_number_id}",
            params={"fields": "display_phone_number,is_on_biz_app,platform_type"},
            headers=headers,
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        phone = _meta_json(phone_response)
        matching_phone = False
        after = None
        for _ in range(20):
            params: dict[str, str | int] = {"fields": "id", "limit": 100}
            if after is not None:
                params["after"] = after
            numbers_response = requests.get(
                (
                    "https://graph.facebook.com/"
                    f"{version}/{messaging_account_id}/phone_numbers"
                ),
                params=params,
                headers=headers,
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            numbers = _meta_json(numbers_response)
            phone_rows = numbers.get("data")
            matching_phone = (
                isinstance(phone_rows, list)
                and any(
                    isinstance(item, dict)
                    and item.get("id") == phone_number_id
                    for item in phone_rows
                )
            )
            if matching_phone:
                break
            paging = numbers.get("paging")
            cursors = paging.get("cursors") if isinstance(paging, dict) else None
            next_after = cursors.get("after") if isinstance(cursors, dict) else None
            if not isinstance(next_after, str) or not next_after:
                break
            after = next_after
    except requests.RequestException as error:
        raise MetaRequestFailed from error

    expected_phone = whatsapp_expected_coexistence_phone()
    display_phone = phone.get("display_phone_number")
    canonical_display_phone = (
        canonicalize_phone(display_phone)
        if isinstance(display_phone, str)
        else None
    )
    if (
        canonical_display_phone != expected_phone
        or phone.get("is_on_biz_app") is not True
        or phone.get("platform_type") != "CLOUD_API"
        or not matching_phone
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Meta did not verify the expected number as an active "
                "WhatsApp Business App coexistence connection"
            ),
        )
    return expected_phone


def _subscribe_app(messaging_account_id: str, access_token: str) -> None:
    version = whatsapp_embedded_signup_graph_api_version()
    try:
        response = requests.post(
            f"https://graph.facebook.com/{version}/{messaging_account_id}/subscribed_apps",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise MetaRequestFailed from error
    payload = _meta_json(response)
    if payload.get("success") is not True:
        raise MetaRequestFailed


@router.get("/embedded-signup/config")
def embedded_signup_config(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    return _public_signup_config()


@router.post(
    "/embedded-signup/complete",
    status_code=status.HTTP_201_CREATED,
)
def complete_embedded_signup(
    request: EmbeddedSignupCompletion,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    _require_enabled()
    phone_number_id, messaging_account_id, business_id = (
        _validate_session_info(request.session_info)
    )

    try:
        access_token = _exchange_signup_code(request.code)
        display_phone_number = _verify_coexistence_number(
            access_token=access_token,
            phone_number_id=phone_number_id,
            messaging_account_id=messaging_account_id,
        )
    except MetaRequestFailed as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Meta signup verification failed; no token was returned",
        ) from error

    try:
        connection = register_connection(
            display_phone_number=display_phone_number,
            phone_number_id=phone_number_id,
            whatsapp_business_account_id=messaging_account_id,
            access_token=access_token,
            connection_type="coexistence",
            meta_business_id=business_id,
            coexistence_enabled=False,
            connection_status="pending",
        )
    except WhatsAppConnectionConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Meta phone-number ID is already registered",
        ) from error
    except (RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp connection could not be stored securely",
        ) from error

    try:
        _subscribe_app(messaging_account_id, access_token)
    except MetaRequestFailed as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "Connection is pending; Meta webhook subscription must be "
                "reconciled by an administrator"
            ),
        ) from error

    try:
        activate_coexistence_connection(connection["connection_id"])
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Meta subscription succeeded but connection activation failed",
        ) from error
    connection["status"] = "active"
    connection["coexistence_enabled"] = True
    return {"connection": connection}


@router.post("/connections/{connection_id}/subscribe")
def retry_coexistence_subscription(
    connection_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    _require_enabled()
    try:
        connection = connection_settings(connection_id)
        if (
            connection["status"] != "pending"
            or connection["connection_type"] != "coexistence"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a pending coexistence connection can be retried",
            )
        access_token = connection_access_token(
            connection_id,
            allow_pending=True,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending WhatsApp connection not found",
        ) from error
    except (ValueError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The stored WhatsApp connection is unavailable",
        ) from error

    try:
        _subscribe_app(
            connection["whatsapp_business_account_id"],
            access_token,
        )
        activate_coexistence_connection(connection_id)
    except (MetaRequestFailed, LookupError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Meta webhook subscription could not be confirmed",
        ) from error
    return {"connection_id": connection_id, "status": "active"}


@router.get("/connections/{connection_id}/coexistence-sync")
def get_coexistence_sync_status(
    connection_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as db_connection:
        rows = db_connection.execute(
            text(
                """
                SELECT sync_type, request_id, status, requested_at, updated_at
                FROM public.whatsapp_connection_sync_requests
                WHERE connection_id = :connection_id
                ORDER BY sync_id
                """
            ),
            {"connection_id": connection_id},
        ).mappings().all()
    return {"sync_requests": [dict(row) for row in rows]}


def _request_one_time_sync(
    *,
    connection_id: int,
    sync_type: str,
    phone_number_id: str,
    access_token: str,
) -> dict[str, Any]:
    with engine.begin() as db_connection:
        reservation = db_connection.execute(
            text(
                """
                INSERT INTO public.whatsapp_connection_sync_requests
                    (connection_id, sync_type, status)
                VALUES (:connection_id, :sync_type, 'pending')
                ON CONFLICT (connection_id, sync_type) DO NOTHING
                RETURNING sync_id
                """
            ),
            {"connection_id": connection_id, "sync_type": sync_type},
        ).mappings().first()
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"The {sync_type} sync was already requested",
        )

    request_id = None
    try:
        response = requests.post(
            (
                "https://graph.facebook.com/"
                f"{whatsapp_embedded_signup_graph_api_version()}/"
                f"{phone_number_id}/smb_app_data"
            ),
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "sync_type": _SYNC_TYPES[sync_type],
            },
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        payload = _meta_json(response)
        request_id = payload.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise MetaRequestFailed
    except (requests.RequestException, MetaRequestFailed) as error:
        with engine.begin() as db_connection:
            db_connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_connection_sync_requests
                    SET status = 'unknown', updated_at = CURRENT_TIMESTAMP
                    WHERE sync_id = :sync_id
                    """
                ),
                {"sync_id": reservation["sync_id"]},
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"The {sync_type} sync outcome is unknown; do not retry "
                "without checking Meta"
            ),
        ) from error

    with engine.begin() as db_connection:
        db_connection.execute(
            text(
                """
                UPDATE public.whatsapp_connection_sync_requests
                SET status = 'accepted',
                    request_id = :request_id,
                    updated_at = CURRENT_TIMESTAMP
                WHERE sync_id = :sync_id
                """
            ),
            {"sync_id": reservation["sync_id"], "request_id": request_id},
        )
    return {"sync_type": sync_type, "status": "accepted"}


@router.post("/connections/{connection_id}/coexistence-sync")
def start_coexistence_sync(
    connection_id: int,
    confirmation: CoexistenceSyncConfirmation,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    if not whatsapp_coexistence_sync_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp coexistence sync is disabled",
        )
    _require_enabled()
    if confirmation.confirm_history_and_contacts is not True:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Administrator confirmation is required before syncing",
        )

    with engine.connect() as db_connection:
        row = db_connection.execute(
            text(
                """
                SELECT phone_number_id, connection_type, coexistence_enabled
                FROM public.whatsapp_connections
                WHERE connection_id = :connection_id
                  AND status = 'active'
                """
            ),
            {"connection_id": connection_id},
        ).mappings().first()
    if (
        row is None
        or row["connection_type"] != "coexistence"
        or row["coexistence_enabled"] is not True
    ):
        raise HTTPException(status_code=404, detail="Active coexistence connection not found")

    try:
        access_token = connection_access_token(connection_id)
    except (LookupError, ValueError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The stored WhatsApp connection is unavailable",
        ) from error

    results = []
    for sync_type in ("contacts", "history"):
        results.append(
            _request_one_time_sync(
                connection_id=connection_id,
                sync_type=sync_type,
                phone_number_id=row["phone_number_id"],
                access_token=access_token,
            )
        )
    return {"sync_requests": results}


def audit_coexistence_webhooks(payload: dict[str, Any]) -> int:
    """Persist only event metadata and a one-way fingerprint, never payloads."""
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return 0

    recorded = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        business_account_id = entry.get("id")
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if (
                not isinstance(change, dict)
                or change.get("field") not in _COEXISTENCE_FIELDS
            ):
                continue
            value = change.get("value")
            value = value if isinstance(value, dict) else {}
            metadata = value.get("metadata")
            phone_number_id = (
                metadata.get("phone_number_id")
                if isinstance(metadata, dict)
                else None
            )
            phone_number_id = (
                phone_number_id
                if isinstance(phone_number_id, str)
                and _META_ID_PATTERN.fullmatch(phone_number_id)
                else None
            )
            business_account_id = (
                business_account_id
                if isinstance(business_account_id, str)
                and _META_ID_PATTERN.fullmatch(business_account_id)
                else None
            )
            event_name = value.get("event")
            event_name = (
                event_name[:100]
                if isinstance(event_name, str)
                else None
            )
            canonical_payload = json.dumps(
                {"entry_id": business_account_id, "change": change},
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            )
            fingerprint = hashlib.sha256(
                canonical_payload.encode("utf-8")
            ).hexdigest()

            registered = (
                connection_for_phone_number_id(phone_number_id)
                if phone_number_id
                else None
            )

            with engine.begin() as db_connection:
                result = db_connection.execute(
                    text(
                        """
                        INSERT INTO public.whatsapp_coexistence_webhook_events
                            (connection_id, whatsapp_business_account_id,
                             phone_number_id, field, event_name,
                             event_fingerprint)
                        VALUES (:connection_id, :account_id, :phone_number_id,
                                :field, :event_name, :fingerprint)
                        ON CONFLICT (event_fingerprint) DO NOTHING
                        RETURNING event_id
                        """
                    ),
                    {
                        "connection_id": (
                            registered.get("connection_id")
                            if registered
                            else None
                        ),
                        "account_id": business_account_id,
                        "phone_number_id": phone_number_id,
                        "field": change["field"],
                        "event_name": event_name,
                        "fingerprint": fingerprint,
                    },
                ).first()
                if result is not None:
                    recorded += 1
    return recorded
