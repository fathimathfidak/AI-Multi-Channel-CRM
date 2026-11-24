"""Admin-only status and encrypted registry for WhatsApp connections."""

import os
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
import requests
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from backend.auth import admin_user
from backend.config import (
    meta_leads_app_id,
    whatsapp_embedded_signup_enabled,
    whatsapp_graph_api_version,
)
from backend.database import engine
from backend.token_encryption import (
    decrypt_whatsapp_token,
    encrypt_whatsapp_token,
)
from backend.whatsapp_phone import canonicalize_phone


router = APIRouter(
    prefix="/admin/settings/integrations/whatsapp",
    tags=["whatsapp-connections"],
)

_META_ID_PATTERN = re.compile(r"[0-9]{1,64}", re.ASCII)
_CONNECTION_STATUSES = {"pending", "active", "inactive", "revoked"}
_CONNECTION_TYPES = {"legacy", "coexistence"}


class LegacyConnectionImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_phone_number: str = Field(min_length=8, max_length=32)


class DashboardConnectionRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_phone_number: str = Field(min_length=8, max_length=32)
    phone_number_id: str = Field(min_length=1, max_length=64)
    whatsapp_business_account_id: str = Field(min_length=1, max_length=64)


class WhatsAppConnectionConflict(Exception):
    """Raised when a Meta phone-number ID is already registered."""


class MetaConnectionVerificationFailed(Exception):
    """Raised when the existing WhatsApp token cannot verify a new number."""


_REQUEST_TIMEOUT_SECONDS = 15


def _public_connection(row: Any, *, source: str = "registry") -> dict[str, Any]:
    return {
        "connection_id": row.get("connection_id"),
        "display_phone_number": row.get("display_phone_number"),
        "phone_number_id": row.get("phone_number_id"),
        "whatsapp_business_account_id": row.get(
            "whatsapp_business_account_id"
        ),
        "connection_type": row.get("connection_type", "legacy"),
        "coexistence_enabled": row.get("coexistence_enabled", False),
        "status": row.get("status"),
        "source": source,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _legacy_connection_status() -> dict[str, Any]:
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID") or None
    business_account_id = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID") or None
    has_token = bool(os.getenv("WHATSAPP_ACCESS_TOKEN"))
    has_any_config = bool(phone_number_id or business_account_id or has_token)
    configured = bool(phone_number_id and has_token)

    return {
        "connection_id": None,
        "display_phone_number": None,
        "phone_number_id": phone_number_id,
        "whatsapp_business_account_id": business_account_id,
        "status": (
            "legacy_configured"
            if configured
            else "incomplete"
            if has_any_config
            else "not_configured"
        ),
        "source": "environment",
        "created_at": None,
        "updated_at": None,
    }


def _raise_if_registry_missing(error: ProgrammingError) -> None:
    sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
    if sqlstate == "42P01":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "WhatsApp connection registry migration "
                "20261116_37 is not applied"
            ),
        ) from error
    if sqlstate == "42703":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "WhatsApp coexistence migration "
                "20261116_38 is not applied"
            ),
        ) from error


def _validate_connection(
    *,
    display_phone_number: str,
    phone_number_id: str,
    whatsapp_business_account_id: str,
    access_token: str,
    connection_status: str,
) -> tuple[str, str, str, str]:
    canonical_phone = canonicalize_phone(display_phone_number)
    if canonical_phone is None:
        raise ValueError("Display phone number must be a valid international number")
    if _META_ID_PATTERN.fullmatch(phone_number_id) is None:
        raise ValueError("Meta phone-number ID is invalid")
    if _META_ID_PATTERN.fullmatch(whatsapp_business_account_id) is None:
        raise ValueError("WhatsApp Business Account ID is invalid")
    if not isinstance(access_token, str) or not access_token.strip():
        raise ValueError("WhatsApp access token is required")
    if connection_status not in _CONNECTION_STATUSES:
        raise ValueError("WhatsApp connection status is invalid")
    return (
        canonical_phone,
        phone_number_id,
        whatsapp_business_account_id,
        access_token,
    )


def register_connection(
    *,
    display_phone_number: str,
    phone_number_id: str,
    whatsapp_business_account_id: str,
    access_token: str,
    connection_type: Literal["legacy", "coexistence"] = "legacy",
    meta_business_id: str | None = None,
    coexistence_enabled: bool = False,
    connection_status: Literal[
        "pending", "active", "inactive", "revoked"
    ] = "pending",
) -> dict[str, Any]:
    """Encrypt and register one connection without returning its token."""
    (
        canonical_phone,
        validated_phone_number_id,
        validated_business_account_id,
        validated_access_token,
    ) = _validate_connection(
        display_phone_number=display_phone_number,
        phone_number_id=phone_number_id,
        whatsapp_business_account_id=whatsapp_business_account_id,
        access_token=access_token,
        connection_status=connection_status,
    )
    if connection_type not in _CONNECTION_TYPES:
        raise ValueError("WhatsApp connection type is invalid")
    if (
        meta_business_id is not None
        and _META_ID_PATTERN.fullmatch(meta_business_id) is None
    ):
        raise ValueError("Meta business ID is invalid")
    encrypted_token = encrypt_whatsapp_token(validated_access_token)

    try:
        with engine.begin() as connection:
            existing = connection.execute(
                text(
                    """
                    SELECT connection_id
                    FROM public.whatsapp_connections
                    WHERE phone_number_id = :phone_number_id
                    """
                ),
                {"phone_number_id": validated_phone_number_id},
            ).first()
            if existing is not None:
                raise WhatsAppConnectionConflict

            row = connection.execute(
                text(
                    """
                    INSERT INTO public.whatsapp_connections (
                        display_phone_number,
                        phone_number_id,
                        whatsapp_business_account_id,
                        connection_type,
                        meta_business_id,
                        coexistence_enabled,
                        access_token_encrypted,
                        status
                    )
                    VALUES (
                        :display_phone_number,
                        :phone_number_id,
                        :whatsapp_business_account_id,
                        :connection_type,
                        :meta_business_id,
                        :coexistence_enabled,
                        :access_token_encrypted,
                        :status
                    )
                    RETURNING connection_id,
                              display_phone_number,
                              phone_number_id,
                              whatsapp_business_account_id,
                              connection_type,
                              meta_business_id,
                              coexistence_enabled,
                              status,
                              created_at,
                              updated_at
                    """
                ),
                {
                    "display_phone_number": canonical_phone,
                    "phone_number_id": validated_phone_number_id,
                    "whatsapp_business_account_id":
                        validated_business_account_id,
                    "connection_type": connection_type,
                    "meta_business_id": meta_business_id,
                    "coexistence_enabled": coexistence_enabled,
                    "access_token_encrypted": encrypted_token,
                    "status": connection_status,
                },
            ).mappings().one()
    except IntegrityError as error:
        raise WhatsAppConnectionConflict from error

    return _public_connection(row)


def _legacy_configuration() -> tuple[str, str, str] | None:
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    business_account_id = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID")
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not phone_number_id or not business_account_id or not access_token:
        return None
    return phone_number_id, business_account_id, access_token


def _meta_get_json(
    path: str,
    *,
    access_token: str,
    params: dict[str, str | int] | None = None,
) -> dict[str, Any]:
    version = whatsapp_graph_api_version()
    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{path}",
            params=params,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise MetaConnectionVerificationFailed from error
    if not response.ok:
        raise MetaConnectionVerificationFailed
    try:
        payload = response.json()
    except ValueError as error:
        raise MetaConnectionVerificationFailed from error
    if not isinstance(payload, dict) or payload.get("error"):
        raise MetaConnectionVerificationFailed
    return payload


def _verify_dashboard_connection(
    *,
    display_phone_number: str,
    phone_number_id: str,
    whatsapp_business_account_id: str,
    access_token: str,
) -> None:
    phone = _meta_get_json(
        phone_number_id,
        access_token=access_token,
        params={
            "fields": "id,display_phone_number,is_on_biz_app,platform_type",
        },
    )
    actual_phone = phone.get("display_phone_number")
    canonical_actual_phone = (
        canonicalize_phone(actual_phone)
        if isinstance(actual_phone, str)
        else None
    )
    if (
        phone.get("id") != phone_number_id
        or canonical_actual_phone != display_phone_number
        or phone.get("is_on_biz_app") is not True
        or phone.get("platform_type") != "CLOUD_API"
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Meta does not confirm this number is connected to both "
                "WhatsApp Business App and Cloud API"
            ),
        )

    cursor: str | None = None
    number_is_in_account = False
    for _ in range(20):
        params: dict[str, str | int] = {"fields": "id", "limit": 100}
        if cursor is not None:
            params["after"] = cursor
        page = _meta_get_json(
            f"{whatsapp_business_account_id}/phone_numbers",
            access_token=access_token,
            params=params,
        )
        phone_rows = page.get("data")
        if isinstance(phone_rows, list) and any(
            isinstance(item, dict) and item.get("id") == phone_number_id
            for item in phone_rows
        ):
            number_is_in_account = True
            break
        paging = page.get("paging")
        cursors = paging.get("cursors") if isinstance(paging, dict) else None
        next_cursor = cursors.get("after") if isinstance(cursors, dict) else None
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    if not number_is_in_account:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Meta does not list this phone number under the configured "
                "WhatsApp Business Account"
            ),
        )

    expected_app_id = meta_leads_app_id()
    subscription = _meta_get_json(
        f"{whatsapp_business_account_id}/subscribed_apps",
        access_token=access_token,
    )
    apps = subscription.get("data")
    app_is_subscribed = isinstance(apps, list) and any(
        isinstance(item, dict)
        and isinstance(item.get("whatsapp_business_api_data"), dict)
        and str(item["whatsapp_business_api_data"].get("id")) == expected_app_id
        for item in apps
    )
    if not app_is_subscribed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The CRM WhatsApp webhook app is not subscribed to the "
                "configured WhatsApp Business Account"
            ),
        )


def connection_for_phone_number_id(phone_number_id: str) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT connection_id, display_phone_number, phone_number_id,
                       whatsapp_business_account_id, connection_type,
                       status, coexistence_enabled
                FROM public.whatsapp_connections
                WHERE phone_number_id = :phone_number_id
                """
            ),
            {"phone_number_id": phone_number_id},
        ).mappings().first()
    return dict(row) if row is not None else None


def active_connection_index() -> dict[str, dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT connection_id, phone_number_id,
                       whatsapp_business_account_id, connection_type,
                       status, coexistence_enabled
                FROM public.whatsapp_connections
                WHERE status = 'active'
                """
            )
        ).mappings().all()
    return {row["phone_number_id"]: dict(row) for row in rows}


def connection_access_token(
    connection_id: int,
    *,
    allow_pending: bool = False,
) -> str:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT access_token_encrypted, status
                FROM public.whatsapp_connections
                WHERE connection_id = :connection_id
                """
            ),
            {"connection_id": connection_id},
        ).mappings().first()
    if row is None:
        raise LookupError("WhatsApp connection not found")
    if row["status"] != "active" and not (
        allow_pending and row["status"] == "pending"
    ):
        raise ValueError("WhatsApp connection is not active")
    return decrypt_whatsapp_token(row["access_token_encrypted"])


def connection_settings(connection_id: int) -> dict[str, Any]:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT connection_id, phone_number_id,
                       whatsapp_business_account_id, connection_type,
                       status, coexistence_enabled, followups_enabled
                FROM public.whatsapp_connections
                WHERE connection_id = :connection_id
                """
            ),
            {"connection_id": connection_id},
        ).mappings().first()
    if row is None:
        raise LookupError("WhatsApp connection not found")
    return dict(row)


def activate_coexistence_connection(connection_id: int) -> None:
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE public.whatsapp_connections
                SET status = 'active',
                    coexistence_enabled = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE connection_id = :connection_id
                  AND connection_type = 'coexistence'
                  AND status = 'pending'
                """
            ),
            {"connection_id": connection_id},
        )
        if result.rowcount != 1:
            raise LookupError("Pending WhatsApp coexistence connection not found")


@router.get("/connections")
def list_whatsapp_connections(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT connection_id,
                           display_phone_number,
                           phone_number_id,
                           whatsapp_business_account_id,
                           connection_type,
                           coexistence_enabled,
                           status,
                           created_at,
                           updated_at
                    FROM public.whatsapp_connections
                    ORDER BY connection_id
                    """
                )
            ).mappings().all()
    except ProgrammingError as error:
        _raise_if_registry_missing(error)
        raise

    connections = [_public_connection(row) for row in rows]
    legacy = _legacy_connection_status()
    registered_phone_ids = {
        item["phone_number_id"] for item in connections
    }
    if (
        legacy["status"] == "legacy_configured"
        and legacy["phone_number_id"] not in registered_phone_ids
    ):
        connections.append(legacy)
    return {"connections": connections}


@router.get("/connections/{connection_id}")
def get_whatsapp_connection(
    connection_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    if connection_id <= 0:
        raise HTTPException(status_code=404, detail="WhatsApp connection not found")
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT connection_id,
                           display_phone_number,
                           phone_number_id,
                           whatsapp_business_account_id,
                           connection_type,
                           coexistence_enabled,
                           status,
                           created_at,
                           updated_at
                    FROM public.whatsapp_connections
                    WHERE connection_id = :connection_id
                    """
                ),
                {"connection_id": connection_id},
            ).mappings().first()
    except ProgrammingError as error:
        _raise_if_registry_missing(error)
        raise

    if row is None:
        raise HTTPException(status_code=404, detail="WhatsApp connection not found")
    return {"connection": _public_connection(row)}


@router.get("/legacy")
def get_legacy_whatsapp_connection_status(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Report the existing environment-backed sender without exposing secrets."""
    return {"connection": _legacy_connection_status()}


@router.post(
    "/connections/register-dashboard",
    status_code=status.HTTP_201_CREATED,
)
def register_dashboard_whatsapp_connection(
    request: DashboardConnectionRegistration,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Register a Dashboard-onboarded number using the existing WABA token."""
    if not whatsapp_embedded_signup_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "WhatsApp multi-connection routing is not enabled; "
                "no connection was registered"
            ),
        )

    legacy = _legacy_configuration()
    if legacy is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The existing WhatsApp Business Account ID and access token "
                "must be configured before registering another number"
            ),
        )
    legacy_phone_number_id, configured_account_id, access_token = legacy

    canonical_phone = canonicalize_phone(request.display_phone_number)
    if canonical_phone is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Display phone number must be a valid international number",
        )
    if _META_ID_PATTERN.fullmatch(request.phone_number_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Meta phone-number ID is invalid",
        )
    if _META_ID_PATTERN.fullmatch(
        request.whatsapp_business_account_id
    ) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="WhatsApp Business Account ID is invalid",
        )
    if request.phone_number_id == legacy_phone_number_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The existing Sales Manager phone number cannot be re-registered",
        )
    if request.whatsapp_business_account_id != configured_account_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The number must be listed under the existing configured "
                "WhatsApp Business Account"
            ),
        )

    try:
        _verify_dashboard_connection(
            display_phone_number=canonical_phone,
            phone_number_id=request.phone_number_id,
            whatsapp_business_account_id=request.whatsapp_business_account_id,
            access_token=access_token,
        )
    except MetaConnectionVerificationFailed as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The existing WhatsApp access token could not verify the "
                "number or its account access. Confirm the Dashboard "
                "onboarding is complete and this token has access to the "
                "number and WhatsApp Business Account; no connection was registered"
            ),
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp Graph API configuration is not available",
        ) from error

    try:
        registered = register_connection(
            display_phone_number=canonical_phone,
            phone_number_id=request.phone_number_id,
            whatsapp_business_account_id=configured_account_id,
            access_token=access_token,
            connection_type="coexistence",
            coexistence_enabled=True,
            connection_status="active",
        )
    except WhatsAppConnectionConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Meta phone-number ID is already registered",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp connection could not be stored securely",
        ) from error
    except ProgrammingError as error:
        _raise_if_registry_missing(error)
        raise

    return {"connection": registered}


@router.post("/connections/import-legacy", status_code=status.HTTP_201_CREATED)
def import_legacy_whatsapp_connection(
    request: LegacyConnectionImport,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    legacy = _legacy_configuration()
    if legacy is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Existing WhatsApp environment configuration is incomplete",
        )
    phone_number_id, business_account_id, access_token = legacy
    try:
        registered = register_connection(
            display_phone_number=request.display_phone_number,
            phone_number_id=phone_number_id,
            whatsapp_business_account_id=business_account_id,
            access_token=access_token,
            connection_status="active",
        )
    except WhatsAppConnectionConflict:
        existing = connection_for_phone_number_id(phone_number_id)
        canonical_requested = canonicalize_phone(request.display_phone_number)
        if (
            existing is None
            or existing.get("connection_type") != "legacy"
            or existing.get("status") != "active"
            or existing.get("display_phone_number") != canonical_requested
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This WhatsApp phone-number ID is already registered",
            )
        registered = _public_connection(existing)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp token encryption is not configured",
        ) from error
    except ProgrammingError as error:
        _raise_if_registry_missing(error)
        raise

    try:
        with engine.begin() as db_connection:
            for table_name in (
                "lead_messages",
                "whatsapp_processed_messages",
                "whatsapp_manual_send_attempts",
                "whatsapp_customer_followup_sequences",
            ):
                db_connection.execute(
                    text(
                        f"""
                        UPDATE public.{table_name}
                        SET whatsapp_connection_id = :connection_id
                        WHERE whatsapp_connection_id IS NULL
                        """
                    ),
                    {"connection_id": registered["connection_id"]},
                )
    except ProgrammingError as error:
        _raise_if_registry_missing(error)
        raise

    return {"connection": registered}
