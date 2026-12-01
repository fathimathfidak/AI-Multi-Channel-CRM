"""Role-scoped staff endpoints for Business Managers and Sales Persons."""

from datetime import date, datetime, timezone
import json
import logging
import os
import re
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
import requests
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import admin_user, business_manager_user, sales_person_user
from backend.config import (
    whatsapp_coexistence_outbound_enabled,
    whatsapp_embedded_signup_enabled,
    whatsapp_graph_api_version,
)
from backend.date_time import attach_timestamp_metadata
from backend.database import (
    business_manager_assignments_table,
    engine,
    lead_assignments_table,
    leads_table,
    market_sources_table,
    priority_table,
    users_table,
)
from backend.lead_filters import build_lead_filter_conditions
from backend.lead_assignment import (
    latest_active_assignment_user_id,
)
from backend.whatsapp_provider import (
    PROVIDER_MESSAGE_ID_PATTERN,
    confirmed_provider_message_id,
    definite_provider_rejection,
)
from backend.whatsapp_followups import schedule_followup_cycle
from backend.whatsapp_connections import (
    connection_access_token,
    connection_settings,
)
from backend.whatsapp_phone import canonicalize_phone


router = APIRouter(prefix="/staff", tags=["staff"])
manual_send_admin_router = APIRouter(
    prefix="/admin/whatsapp",
    tags=["whatsapp-manual-send-reconciliation"],
)
logger = logging.getLogger(__name__)
OUTGOING_MESSAGE_MARKER = "[[crm-sales-person-outgoing-v1]]"
CONSENT_TOKEN_LINK_PATTERN = re.compile(
    r"(https?://\S*/whatsapp-consent#token=)[A-Za-z0-9_-]{32,128}",
    re.IGNORECASE,
)
WHATSAPP_REQUEST_TIMEOUT_SECONDS = 15
WHATSAPP_TEMPLATE_MAX_PAGES = 20
WHATSAPP_TEMPLATE_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*[^{}]+\s*\}\}")


class WhatsAppReply(BaseModel):
    message: str = Field(min_length=1, max_length=4096)
    connection_id: int | None = Field(default=None, ge=0)


class WhatsAppTemplateReply(BaseModel):
    connection_id: int | None = Field(default=None, ge=0)
    template_name: str = Field(
        min_length=1,
        max_length=256,
        pattern=r"^[a-z][a-z0-9_]{0,255}$",
    )
    template_language: str = Field(
        min_length=2,
        max_length=16,
        pattern=r"^[a-z]{2,3}(_[A-Z]{2})?$",
    )
    components: list[dict[str, Any]] = Field(default_factory=list, max_length=10)


class ManualSendAttemptReconciliation(BaseModel):
    outcome: str = Field(pattern="^(accepted|failed)$")
    evidence_reference: str = Field(
        min_length=1,
        max_length=512,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$",
    )
    provider_message_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        pattern=PROVIDER_MESSAGE_ID_PATTERN,
    )
    accepted_at: datetime | None = None

    @model_validator(mode="after")
    def validate_outcome_evidence(self) -> "ManualSendAttemptReconciliation":
        if ".." in self.evidence_reference or "://" in self.evidence_reference:
            raise ValueError("Invalid reconciliation evidence reference")
        if self.outcome == "accepted":
            if self.provider_message_id is None or self.accepted_at is None:
                raise ValueError(
                    "Confirmed acceptance requires provider ID and time"
                )
            if self.accepted_at.tzinfo is None:
                raise ValueError("Acceptance time must include a timezone")
        elif (
            self.provider_message_id is not None
            or self.accepted_at is not None
        ):
            raise ValueError(
                "Definite failure must not include acceptance evidence"
            )
        return self


def _manual_message_identity(
    connection: Any,
    lead_id: int,
    salesperson_id: int,
    *,
    connection_id: int | None = None,
    legacy_connection: bool = False,
):
    connection_filter = ""
    parameters = {
        "lead_id": lead_id,
        "sales_person_id": salesperson_id,
    }
    if connection_id is not None:
        if not whatsapp_embedded_signup_enabled():
            raise HTTPException(
                status_code=503,
                detail="WhatsApp multi-connection routing is not enabled",
            )
        if connection_id == 0 or legacy_connection:
            connection_filter = "AND message.whatsapp_connection_id IS NULL"
        else:
            connection_filter = (
                "AND message.whatsapp_connection_id = :connection_id"
            )
            parameters["connection_id"] = connection_id
    return connection.execute(
        text(
            f"""
            SELECT lead.phone,
                   lead.canonical_phone,
                   EXISTS (
                       SELECT 1
                       FROM public.whatsapp_consent_global_opt_outs AS opt_out
                       WHERE opt_out.lead_id = lead.lead_id
                         AND opt_out.phone_e164 = regexp_replace(
                             COALESCE(lead.canonical_phone, lead.phone),
                             '[^0-9]', '', 'g'
                         )
                   ) AS globally_opted_out,
                   latest.provider_event_at AS latest_inbound_at,
                   COALESCE(
                       latest.provider_event_at >
                           statement_timestamp() - INTERVAL '24 hours'
                       AND latest.provider_event_at <= statement_timestamp(),
                       false
                   ) AS service_window_open
            FROM public.lead_assignments AS assignment
            JOIN public.leads AS lead
              ON lead.lead_id = assignment.lead_id
            LEFT JOIN LATERAL (
                SELECT message.provider_event_at
                FROM public.whatsapp_processed_messages AS message
                WHERE message.lead_id = lead.lead_id
                  AND message.direction = 'inbound'
                  AND message.signature_verified IS TRUE
                  {connection_filter}
                  AND regexp_replace(
                      message.sender_e164, '[^0-9]', '', 'g'
                  ) = regexp_replace(
                      COALESCE(lead.canonical_phone, lead.phone),
                      '[^0-9]', '', 'g'
                  )
                ORDER BY message.provider_event_at DESC NULLS LAST,
                         message.ingested_at DESC, message.message_id DESC
                LIMIT 1
            ) AS latest ON TRUE
            WHERE assignment.lead_id = :lead_id
              AND assignment.user_id = :sales_person_id
              AND assignment.unassigned_at IS NULL
            LIMIT 1
            FOR UPDATE OF assignment, lead
            """
        ),
        parameters,
    ).mappings().first()


def _person_response(row: Any) -> dict[str, Any]:
    return {
        "user_id": row["user_id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "phone": row["phone"],
        "user_type_id": row["user_type_id"],
        "status": row.get("status", 1),
    }


def _lead_response(row: Any) -> dict[str, Any]:
    return {
        "lead_id": row["lead_id"],
        "company": row["company"],
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "source": row["source"],
        "message": row["message"],
        "campaign_id": row["campaign_id"],
        "location": row["location"],
        "priority_id": row["priority_id"],
        "market_source_id": row["market_source_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "timestamp_metadata": row.get("timestamp_metadata", {}),
    }


def _active_manager_assignment(business_manager_id: int, sales_person_id: int):
    return select(business_manager_assignments_table.c.id).where(
        business_manager_assignments_table.c.business_manager_id
        == business_manager_id,
        business_manager_assignments_table.c.sales_person_id
        == sales_person_id,
        business_manager_assignments_table.c.unassigned_at.is_(None),
    )


def _redact_consent_token_link(message: str) -> str:
    return CONSENT_TOKEN_LINK_PATTERN.sub(r"\1[redacted]", message)


def _require_coexistence_outbound_enabled(
    connection_id: int | None,
) -> None:
    if connection_id is None or connection_id == 0:
        return
    try:
        if not whatsapp_embedded_signup_enabled():
            return
        connection = connection_settings(connection_id)
        if (
            connection["connection_type"] == "coexistence"
            and not whatsapp_coexistence_outbound_enabled()
        ):
            raise HTTPException(
                status_code=503,
                detail=(
                    "Manual sending from WhatsApp coexistence connections "
                    "is disabled"
                ),
            )
    except (LookupError, RuntimeError) as error:
        raise HTTPException(
            status_code=503,
            detail="The selected WhatsApp connection is unavailable",
        ) from error


def _whatsapp_api_settings(
    *,
    require_waba: bool = False,
    connection_id: int | None = None,
) -> tuple[str, str, str]:
    if connection_id == 0:
        connection_id = None
    try:
        api_version = whatsapp_graph_api_version()
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp Graph API version is not configured correctly",
        ) from error

    if connection_id is not None:
        if not whatsapp_embedded_signup_enabled():
            raise HTTPException(
                status_code=503,
                detail="WhatsApp multi-connection routing is not enabled",
            )
        try:
            connection = connection_settings(connection_id)
            access_token = connection_access_token(connection_id)
        except (LookupError, ValueError, RuntimeError) as error:
            raise HTTPException(
                status_code=503,
                detail="The selected WhatsApp connection is unavailable",
            ) from error
        if connection["status"] != "active":
            raise HTTPException(
                status_code=503,
                detail="The selected WhatsApp connection is not active",
            )
        return (
            api_version,
            access_token,
            (
                connection["whatsapp_business_account_id"]
                if require_waba
                else connection["phone_number_id"]
            ),
        )

    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    business_account_id = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID")
    if not access_token or (require_waba and not business_account_id):
        raise HTTPException(
            status_code=503,
            detail="WhatsApp template access is not configured",
        )
    if require_waba:
        return api_version, access_token, business_account_id
    if not phone_number_id:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp Cloud API is not configured",
        )
    return api_version, access_token, phone_number_id


def _approved_whatsapp_templates(
    connection_id: int | None = None,
) -> list[dict[str, Any]]:
    if connection_id is None:
        api_version, access_token, business_account_id = (
            _whatsapp_api_settings(require_waba=True)
        )
    else:
        api_version, access_token, business_account_id = (
            _whatsapp_api_settings(
                require_waba=True,
                connection_id=connection_id,
            )
        )
    url = (
        f"https://graph.facebook.com/{api_version}/"
        f"{business_account_id}/message_templates"
    )
    params: dict[str, str | int] = {
        "fields": "name,language,status,category,components",
        "status": "APPROVED",
        "limit": 100,
    }
    templates: dict[tuple[str, str], dict[str, Any]] = {}
    seen_cursors: set[str] = set()

    for page in range(WHATSAPP_TEMPLATE_MAX_PAGES):
        try:
            response = requests.get(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
                timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
            )
        except requests.RequestException as error:
            logger.warning(
                "WhatsApp template lookup failed (error_type=%s)",
                type(error).__name__,
            )
            raise HTTPException(
                status_code=503,
                detail="Approved WhatsApp templates are temporarily unavailable",
            ) from error

        if not response.ok:
            logger.warning(
                "WhatsApp template lookup was rejected (status_code=%s)",
                getattr(response, "status_code", None),
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    "Meta could not authorize access to approved WhatsApp "
                    "templates; verify WhatsApp business permissions"
                ),
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise HTTPException(
                status_code=502,
                detail="Meta returned an invalid WhatsApp template response",
            ) from error
        if not isinstance(payload, dict) or not isinstance(
            payload.get("data"), list
        ):
            raise HTTPException(
                status_code=502,
                detail="Meta returned an invalid WhatsApp template response",
            )

        for item in payload["data"]:
            if (
                not isinstance(item, dict)
                or item.get("status") != "APPROVED"
                or not isinstance(item.get("name"), str)
                or not isinstance(item.get("language"), str)
                or not isinstance(item.get("components"), list)
            ):
                continue
            key = (item["name"], item["language"])
            templates[key] = {
                "name": item["name"],
                "language": item["language"],
                "status": item["status"],
                "category": item.get("category"),
                "components": item["components"],
            }

        paging = payload.get("paging")
        cursors = paging.get("cursors") if isinstance(paging, dict) else None
        cursor = cursors.get("after") if isinstance(cursors, dict) else None
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in seen_cursors:
            raise HTTPException(
                status_code=502,
                detail="Meta returned invalid WhatsApp template pagination",
            )
        seen_cursors.add(cursor)
        params["after"] = cursor
    else:
        raise HTTPException(
            status_code=502,
            detail="Meta returned too many WhatsApp template pages",
        )

    return sorted(
        templates.values(),
        key=lambda template: (template["name"], template["language"]),
    )


def _template_parameter_specs(
    template_components: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for component in template_components:
        if not isinstance(component, dict):
            continue
        component_type = str(component.get("type", "")).upper()
        if component_type in {"HEADER", "BODY"}:
            if component_type == "HEADER":
                header_format = str(component.get("format", "")).upper()
                if header_format in {"IMAGE", "VIDEO", "DOCUMENT"}:
                    specs.append({
                        "type": "header",
                        "parameter_type": header_format.lower(),
                        "count": 1,
                    })
                    continue
                if header_format not in {"", "TEXT"}:
                    raise HTTPException(
                        status_code=422,
                        detail="This approved template uses unsupported parameters",
                    )
            text_value = component.get("text", "")
            if not isinstance(text_value, str):
                continue
            count = len(WHATSAPP_TEMPLATE_PLACEHOLDER_PATTERN.findall(
                text_value
            ))
            if count:
                specs.append({
                    "type": component_type.lower(),
                    "parameter_type": "text",
                    "count": count,
                })
        elif component_type == "BUTTONS":
            buttons = component.get("buttons", [])
            if not isinstance(buttons, list):
                continue
            for index, button in enumerate(buttons):
                if not isinstance(button, dict):
                    continue
                button_type = str(button.get("type", "")).upper()
                if button_type == "QUICK_REPLY":
                    specs.append({
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": str(index),
                        "parameter_type": "payload",
                        "count": 1,
                    })
                elif button_type == "URL":
                    url = button.get("url", "")
                    if not isinstance(url, str):
                        continue
                    count = len(
                        WHATSAPP_TEMPLATE_PLACEHOLDER_PATTERN.findall(url)
                    )
                    if count:
                        specs.append({
                            "type": "button",
                            "sub_type": "url",
                            "index": str(index),
                            "parameter_type": "text",
                            "count": count,
                        })
    return specs


def _validated_template_components(
    template: dict[str, Any],
    submitted_components: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    specs = _template_parameter_specs(template["components"])
    if len(submitted_components) != len(specs):
        raise HTTPException(
            status_code=422,
            detail="Template parameters do not match the approved template",
        )

    normalized: list[dict[str, Any]] = []
    for spec, component in zip(specs, submitted_components):
        if not isinstance(component, dict):
            raise HTTPException(
                status_code=422,
                detail="Template parameters do not match the approved template",
            )
        expected_keys = {"type", "parameters"}
        if spec["type"] == "button":
            expected_keys.update({"sub_type", "index"})
        if set(component) != expected_keys:
            raise HTTPException(
                status_code=422,
                detail="Template parameters do not match the approved template",
            )
        if (
            component.get("type") != spec["type"]
            or component.get("sub_type") != spec.get("sub_type")
            or component.get("index") != spec.get("index")
        ):
            raise HTTPException(
                status_code=422,
                detail="Template parameters do not match the approved template",
            )
        parameters = component.get("parameters")
        if (
            not isinstance(parameters, list)
            or len(parameters) != spec["count"]
        ):
            raise HTTPException(
                status_code=422,
                detail="Template parameters do not match the approved template",
            )

        validated_parameters: list[dict[str, Any]] = []
        for parameter in parameters:
            if not isinstance(parameter, dict):
                raise HTTPException(
                    status_code=422,
                    detail="Template parameters do not match the approved template",
                )
            parameter_type = spec["parameter_type"]
            if parameter_type in {"text", "payload"}:
                expected_key = "text" if parameter_type == "text" else "payload"
                if (
                    set(parameter) != {"type", expected_key}
                    or parameter.get("type") != parameter_type
                    or not isinstance(parameter.get(expected_key), str)
                    or not parameter[expected_key]
                    or len(parameter[expected_key]) > 1024
                ):
                    raise HTTPException(
                        status_code=422,
                        detail="Template parameters do not match the approved template",
                    )
                validated_parameters.append(parameter)
                continue

            media_key = parameter_type
            media = parameter.get(media_key)
            if (
                set(parameter) != {"type", media_key}
                or parameter.get("type") != parameter_type
                or not isinstance(media, dict)
                or len(media) != 1
                or not isinstance(media.get("link") or media.get("id"), str)
                or not (media.get("link") or media.get("id"))
            ):
                raise HTTPException(
                    status_code=422,
                    detail="Template parameters do not match the approved template",
                )
            validated_parameters.append(parameter)

        normalized_component = {
            "type": spec["type"],
            "parameters": validated_parameters,
        }
        if spec["type"] == "button":
            normalized_component.update({
                "sub_type": spec["sub_type"],
                "index": spec["index"],
            })
        normalized.append(normalized_component)

    try:
        serialized = json.dumps(normalized, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=422,
            detail="Template parameters are invalid",
        ) from error
    if len(serialized) > 32768:
        raise HTTPException(
            status_code=422,
            detail="Template parameters exceed the allowed size",
        )
    return normalized


def _begin_manual_send_attempt(
    *,
    lead_id: int,
    sales_person_id: int,
    message: str,
    message_type: str = "text",
    template_name: str | None = None,
    template_language: str | None = None,
    template_components: list[dict[str, Any]] | None = None,
    connection_id: int | None = None,
) -> tuple[UUID, str]:
    attempt_id = uuid4()
    stored_message = _redact_consent_token_link(message)
    stored_connection_id = (
        connection_id if connection_id is not None and connection_id > 0 else None
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                SELECT lead_id
                FROM public.leads
                WHERE lead_id = :lead_id
                FOR UPDATE
                """
            ),
            {"lead_id": lead_id},
        )
        lead = _manual_message_identity(
            connection,
            lead_id,
            sales_person_id,
            connection_id=connection_id,
        )
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not assigned")

        unresolved_attempt = connection.execute(
            text(
                """
                SELECT attempt_id, status
                FROM public.whatsapp_manual_send_attempts
                WHERE lead_id = :lead_id
                  AND status IN ('processing', 'unknown')
                ORDER BY started_at, attempt_id
                LIMIT 1
                """
            ),
            {"lead_id": lead_id},
        ).mappings().first()
        if unresolved_attempt is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "An earlier WhatsApp send attempt has an unresolved "
                    "outcome; reconcile attempt "
                    f"{unresolved_attempt['attempt_id']} before sending"
                ),
            )

        phone = lead["phone"]
        canonical_phone = lead["canonical_phone"]
        if not isinstance(phone, str) or not phone:
            raise HTTPException(
                status_code=422,
                detail="Lead does not have a valid WhatsApp phone number",
            )
        if (
            canonical_phone is not None
            and canonicalize_phone(canonical_phone) != canonical_phone
        ):
            raise HTTPException(
                status_code=422,
                detail="Lead canonical phone identity is invalid",
            )
        normalized_phone = (
            canonical_phone
            if canonical_phone is not None
            else canonicalize_phone(phone)
        )
        recipient_phone = (
            normalized_phone[1:]
            if normalized_phone is not None
            else phone
        )
        if lead["globally_opted_out"]:
            raise HTTPException(
                status_code=409,
                detail="The customer has opted out of WhatsApp messages",
            )
        if lead["latest_inbound_at"] is None:
            raise HTTPException(
                status_code=409,
                detail="A verified customer message is required before sending",
            )
        if message_type == "text" and not lead["service_window_open"]:
            raise HTTPException(
                status_code=409,
                detail=(
                    "The WhatsApp 24-hour customer service window has expired; "
                    "no approved template is configured"
                ),
            )
        connection_column = (
            ", whatsapp_connection_id"
            if stored_connection_id is not None
            else ""
        )
        connection_value = (
            ", :connection_id"
            if stored_connection_id is not None
            else ""
        )
        attempt_parameters = {
            "attempt_id": attempt_id,
            "lead_id": lead_id,
            "sales_person_id": sales_person_id,
            "phone_e164": canonical_phone,
            "recipient_phone": recipient_phone,
            "message_text": stored_message,
            "message_type": message_type,
            "template_name": template_name,
            "template_language": template_language,
            "template_components": (
                json.dumps(template_components)
                if template_components is not None
                else None
            ),
        }
        if stored_connection_id is not None:
            attempt_parameters["connection_id"] = stored_connection_id
        connection.execute(
            text(
                f"""
                INSERT INTO public.whatsapp_manual_send_attempts
                    (attempt_id, lead_id, sales_person_id, phone_e164,
                     recipient_phone, message_text, message_type,
                     template_name, template_language, template_components,
                     status{connection_column})
                VALUES
                    (:attempt_id, :lead_id, :sales_person_id, :phone_e164,
                     :recipient_phone, :message_text, :message_type,
                     :template_name, :template_language,
                     CAST(:template_components AS JSONB), 'processing'
                     {connection_value})
                """
            ),
            attempt_parameters,
        )
    return attempt_id, recipient_phone


def _record_manual_send_outcome(
    attempt_id: UUID,
    lead_id: int,
    outcome: str,
    *,
    provider_message_id: str | None = None,
    accepted_at: datetime | None = None,
    reason: str | None = None,
    reconciliation_reference: str | None = None,
    reconciled_by: int | None = None,
) -> tuple[bool, bool]:
    if outcome not in {"accepted", "failed", "unknown"}:
        raise ValueError(f"Unsupported manual WhatsApp outcome: {outcome}")
    if outcome == "accepted" and (
        provider_message_id is None or accepted_at is None
    ):
        raise ValueError(
            "Confirmed manual WhatsApp acceptance requires provider evidence"
        )

    follow_up_scheduled = False
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                SELECT lead_id
                FROM public.leads
                WHERE lead_id = :lead_id
                FOR UPDATE
                """
            ),
            {"lead_id": lead_id},
        )
        connection_column = (
            "whatsapp_connection_id"
            if whatsapp_embedded_signup_enabled()
            else "NULL::BIGINT AS whatsapp_connection_id"
        )
        attempt = connection.execute(
            text(
                f"""
                SELECT lead_id, sales_person_id, phone_e164, message_text,
                      status, provider_message_id, history_recorded_at,
                      {connection_column}
                FROM public.whatsapp_manual_send_attempts
                WHERE attempt_id = :attempt_id
                FOR UPDATE
                """
            ),
            {"attempt_id": attempt_id},
        ).mappings().first()
        if attempt is None:
            raise RuntimeError("Manual WhatsApp send attempt disappeared")

        if outcome != "accepted":
            if attempt["status"] == "accepted":
                return True, False
            if attempt["status"] == "failed":
                return False, False
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_manual_send_attempts
                    SET status = :status,
                        completed_at = COALESCE(
                            completed_at, clock_timestamp()
                        ),
                        outcome_reason = :reason,
                        reconciliation_reference =
                            COALESCE(:reconciliation_reference,
                                     reconciliation_reference),
                        reconciled_by =
                            COALESCE(:reconciled_by, reconciled_by),
                        reconciled_at = CASE
                            WHEN :reconciled_by IS NULL
                                THEN reconciled_at
                            ELSE clock_timestamp()
                        END
                    WHERE attempt_id = :attempt_id
                    """
                ),
                {
                    "attempt_id": attempt_id,
                    "status": outcome,
                    "reason": reason,
                    "reconciliation_reference": reconciliation_reference,
                    "reconciled_by": reconciled_by,
                },
            )
            return False, False

        if attempt["status"] == "accepted":
            if attempt["provider_message_id"] != provider_message_id:
                raise RuntimeError(
                    "Conflicting Meta acceptance for manual send attempt"
                )
            return True, False
        if attempt["status"] == "failed":
            raise RuntimeError(
                "A failed manual send attempt cannot be reconciled as accepted"
            )
        if attempt["provider_message_id"] not in (None, provider_message_id):
            raise RuntimeError(
                "Conflicting Meta acceptance for manual send attempt"
            )

        assert accepted_at is not None
        connection.execute(
            text(
                """
                UPDATE public.whatsapp_manual_send_attempts
                SET status = 'accepted',
                    provider_message_id = :provider_message_id,
                    accepted_at = :accepted_at,
                    history_recorded_at = COALESCE(
                        history_recorded_at, clock_timestamp()
                    ),
                    completed_at = COALESCE(
                        completed_at, clock_timestamp()
                    ),
                    outcome_reason = NULL,
                    reconciliation_reference =
                        COALESCE(:reconciliation_reference,
                                 reconciliation_reference),
                    reconciled_by = COALESCE(:reconciled_by, reconciled_by),
                    reconciled_at = CASE
                        WHEN :reconciled_by IS NULL
                            THEN reconciled_at
                        ELSE clock_timestamp()
                    END
                WHERE attempt_id = :attempt_id
                """
            ),
            {
                "attempt_id": attempt_id,
                "provider_message_id": provider_message_id,
                "accepted_at": accepted_at,
                "reconciliation_reference": reconciliation_reference,
                "reconciled_by": reconciled_by,
            },
        )
        if attempt["history_recorded_at"] is None:
            history_parameters = {
                "message": (
                    f"{OUTGOING_MESSAGE_MARKER}{attempt['message_text']}"
                ),
                "message_datetime": accepted_at.replace(tzinfo=None),
                "lead_id": attempt["lead_id"],
                "sales_person_id": attempt["sales_person_id"],
            }
            if whatsapp_embedded_signup_enabled():
                history_columns = ", whatsapp_connection_id"
                history_value = ", :connection_id"
                history_parameters["connection_id"] = (
                    attempt.get("whatsapp_connection_id")
                )
            else:
                history_columns = ""
                history_value = ""
            connection.execute(
                text(
                    f"""
                    INSERT INTO public.lead_messages
                        (messages, message_datetime, message_lead_id,
                         message_sales_person_id{history_columns})
                    VALUES
                        (:message, :message_datetime, :lead_id,
                         :sales_person_id{history_value})
                    """
                ),
                history_parameters,
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_manual_send_attempts
                    SET history_recorded_at = clock_timestamp()
                    WHERE attempt_id = :attempt_id
                      AND history_recorded_at IS NULL
                    """
                ),
                {"attempt_id": attempt_id},
            )
        follow_up_scheduled = schedule_followup_cycle(
            connection,
            lead_id=attempt["lead_id"],
            sales_person_id=attempt["sales_person_id"],
            trigger_message_id=provider_message_id,
            accepted_at=accepted_at,
            connection_id=attempt.get("whatsapp_connection_id"),
        )

    return True, follow_up_scheduled


@router.get("/business-manager/me")
def business_manager_me(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/business-manager/sales-persons")
def business_manager_sales_persons(
    user: dict[str, Any] = Depends(business_manager_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
    search: str | None = Query(None, max_length=200),
    status: str = Query("all", pattern="^(all|active|inactive)$"),
) -> dict[str, Any]:
    filters = [
        business_manager_assignments_table.c.business_manager_id
        == user["user_id"],
        business_manager_assignments_table.c.unassigned_at.is_(None),
        users_table.c.user_type_id == 3,
    ]
    if status == "active":
        filters.append(users_table.c.status == 1)
    elif status == "inactive":
        filters.append(users_table.c.status.in_((0, 2)))
    if search:
        term = search.strip()
        if term:
            pattern = f"%{term}%"
            search_filters = [
                users_table.c.first_name.ilike(pattern, escape="\\"),
                users_table.c.last_name.ilike(pattern, escape="\\"),
                func.concat_ws(
                    " ",
                    users_table.c.first_name,
                    users_table.c.last_name,
                ).ilike(pattern, escape="\\"),
                users_table.c.email.ilike(pattern, escape="\\"),
                users_table.c.phone.ilike(pattern, escape="\\"),
            ]
            digits = re.sub(r"\D", "", term)
            if digits:
                search_filters.append(
                    func.regexp_replace(
                        users_table.c.phone,
                        "[^0-9]",
                        "",
                        "g",
                    ).ilike(f"%{digits}%", escape="\\")
                )
            filters.append(or_(*search_filters))
    statement = (
        select(users_table)
        .select_from(
            business_manager_assignments_table
            .join(
                users_table,
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
            )
        )
        .where(*filters)
        .order_by(users_table.c.first_name, users_table.c.last_name)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    count_statement = (
        select(func.count(users_table.c.user_id))
        .select_from(
            business_manager_assignments_table.join(
                users_table,
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
            )
        )
        .where(*filters)
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        total_count = int(
            connection.execute(count_statement).scalar_one()
        )
        lead_rows = connection.execute(select(
            lead_assignments_table.c.user_id,
        ).where(
            lead_assignments_table.c.unassigned_at.is_(None),
        )).all()
    lead_counts: dict[int, int] = {}
    for row in lead_rows:
        lead_counts[row[0]] = lead_counts.get(row[0], 0) + 1
    return {
        "sales_persons": [
            {
                **_person_response(row),
                "lead_count": lead_counts.get(row["user_id"], 0),
            }
            for row in rows
        ],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": (total_count + page_size - 1) // page_size,
        "has_next": page < (total_count + page_size - 1) // page_size,
        "has_previous": page > 1 and total_count > 0,
    }


@router.get("/business-manager/sales-persons/{sales_person_id}/leads")
def business_manager_sales_person_leads(
    sales_person_id: int,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = (
        select(
            leads_table.c.lead_id,
            leads_table.c.company,
            leads_table.c.name,
            leads_table.c.email,
            leads_table.c.phone,
            leads_table.c.source,
            leads_table.c.message,
            leads_table.c.campaign_id,
            leads_table.c.location,
            leads_table.c.priority_id,
            leads_table.c.market_source_id,
            leads_table.c.created_at,
            leads_table.c.updated_at,
        )
        .select_from(
            business_manager_assignments_table
            .join(
                lead_assignments_table,
                business_manager_assignments_table.c.sales_person_id
                == lead_assignments_table.c.user_id,
            )
            .join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
        )
        .where(
            business_manager_assignments_table.c.business_manager_id
            == user["user_id"],
            business_manager_assignments_table.c.sales_person_id
            == sales_person_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
            lead_assignments_table.c.user_id == sales_person_id,
            lead_assignments_table.c.unassigned_at.is_(None),
        )
        .order_by(leads_table.c.created_at.desc())
    )
    with engine.connect() as connection:
        manager_assignment = connection.execute(
            _active_manager_assignment(user["user_id"], sales_person_id)
        ).first()
        if manager_assignment is None:
            raise HTTPException(
                status_code=404, detail="Sales Person not assigned")
        rows = connection.execute(statement).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.leads",
            rows,
            "lead_id",
        )
    return {"leads": [_lead_response(row) for row in rows]}


@router.get("/sales-person/me")
def sales_person_me(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/sales-person/lead-options")
def sales_person_lead_options(
    _user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return source and priority choices for a salesperson's lead filters."""
    with engine.connect() as connection:
        sources = connection.execute(
            select(market_sources_table).order_by(
                market_sources_table.c.market_source_id,
            )
        ).mappings().all()
        priorities = connection.execute(
            select(priority_table).order_by(priority_table.c.priority_id)
        ).mappings().all()
    return {
        "market_sources": [dict(row) for row in sources],
        "priorities": [dict(row) for row in priorities],
    }


@router.get("/sales-person/leads")
def sales_person_leads(
    user: dict[str, Any] = Depends(sales_person_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
    search: str | None = Query(None, max_length=200),
    market_source_id: int | None = Query(None, ge=1),
    priority_id: int | None = Query(None, ge=1),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
) -> dict[str, Any]:
    filters = build_lead_filter_conditions(
        search=search,
        market_source_id=market_source_id,
        priority_id=priority_id,
        from_date=from_date,
        to_date=to_date,
    )
    assignment_filters = [
        lead_assignments_table.c.user_id == user["user_id"],
        lead_assignments_table.c.unassigned_at.is_(None),
        latest_active_assignment_user_id(
            leads_table.c.lead_id,
        ) == user["user_id"],
        *filters,
    ]
    statement = (
        select(
            leads_table.c.lead_id,
            leads_table.c.company,
            leads_table.c.name,
            leads_table.c.email,
            leads_table.c.phone,
            leads_table.c.source,
            leads_table.c.message,
            leads_table.c.campaign_id,
            leads_table.c.location,
            leads_table.c.priority_id,
            leads_table.c.market_source_id,
            leads_table.c.created_at,
            leads_table.c.updated_at,
            market_sources_table.c.name.label("source_name"),
            priority_table.c.name.label("priority_name"),
        )
        .select_from(
            lead_assignments_table.join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
            .outerjoin(
                market_sources_table,
                leads_table.c.market_source_id
                == market_sources_table.c.market_source_id,
            )
            .outerjoin(
                priority_table,
                leads_table.c.priority_id == priority_table.c.priority_id,
            )
        )
        .where(*assignment_filters)
        .distinct()
        .order_by(leads_table.c.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    count_statement = (
        select(func.count(func.distinct(leads_table.c.lead_id)))
        .select_from(
            lead_assignments_table.join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id,
            )
        )
        .where(*assignment_filters)
    )
    with engine.connect() as connection:
        total_count = int(connection.execute(count_statement).scalar_one())
        rows = connection.execute(statement).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.leads",
            rows,
            "lead_id",
        )
    total_pages = (total_count + page_size - 1) // page_size
    return {
        "leads": [
            {
                **_lead_response(row),
                "source": row["source_name"],
                "priority": row["priority_name"],
            }
            for row in rows
        ],
        "current_page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }


@router.get("/sales-person/leads/{lead_id}/messages")
def sales_person_lead_messages(
    lead_id: int,
    connection_id: int | None = Query(default=None, ge=0),
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    if connection_id is not None and not whatsapp_embedded_signup_enabled():
        raise HTTPException(
            status_code=503,
            detail="WhatsApp multi-connection routing is not enabled",
        )
    connection_filter = ""
    if connection_id is not None:
        connection_filter = (
            "AND lead_messages.whatsapp_connection_id IS NULL"
            if connection_id == 0
            else "AND lead_messages.whatsapp_connection_id = :connection_id"
        )
    statement = text(
        f"""
        SELECT lead_messages.messages, lead_messages.message_datetime
        FROM public.lead_assignments AS assignment
        JOIN public.leads AS lead
            ON lead.lead_id = assignment.lead_id
        LEFT JOIN public.lead_messages AS lead_messages
            ON lead_messages.message_lead_id = lead.lead_id
        WHERE assignment.lead_id = :lead_id
            AND assignment.user_id = :sales_person_id
            AND assignment.unassigned_at IS NULL
            {connection_filter}
        ORDER BY lead_messages.message_datetime ASC,
                 lead_messages."message_ID" ASC
        """
    )
    parameters = {
        "lead_id": lead_id,
        "sales_person_id": user["user_id"],
    }
    if connection_id is not None and connection_id > 0:
        parameters["connection_id"] = connection_id
    with engine.connect() as connection:
        rows = connection.execute(
            statement,
            parameters,
        ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    return {
        "messages": [
            {
                "message": row["messages"].removeprefix(
                    OUTGOING_MESSAGE_MARKER
                ),
                "message_datetime": row["message_datetime"],
                "is_outgoing": row["messages"].startswith(
                    OUTGOING_MESSAGE_MARKER
                ),
                "sender": (
                    "You"
                    if row["messages"].startswith(OUTGOING_MESSAGE_MARKER)
                    else "Lead"
                ),
            }
            for row in rows
            if row["messages"] is not None
        ]
    }


@router.get("/sales-person/leads/{lead_id}/whatsapp-conversations")
def sales_person_lead_whatsapp_conversations(
    lead_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        assigned = connection.execute(
            text(
                """
                SELECT 1
                FROM public.lead_assignments AS assignment
                WHERE assignment.lead_id = :lead_id
                  AND assignment.user_id = :sales_person_id
                  AND assignment.unassigned_at IS NULL
                LIMIT 1
                """
            ),
            {"lead_id": lead_id, "sales_person_id": user["user_id"]},
        ).first()
    if assigned is None:
        raise HTTPException(status_code=404, detail="Lead not assigned")

    if not whatsapp_embedded_signup_enabled():
        return {
            "conversations": [
                {
                    "connection_id": None,
                    "display_phone_number": None,
                    "label": "Configured WhatsApp number",
                    "latest_message_at": None,
                }
            ]
        }

    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT lead_messages.whatsapp_connection_id AS connection_id,
                       whatsapp_connection.display_phone_number,
                       MAX(lead_messages.message_datetime) AS latest_message_at
                FROM public.lead_assignments AS assignment
                LEFT JOIN public.lead_messages AS lead_messages
                  ON lead_messages.message_lead_id = assignment.lead_id
                LEFT JOIN public.whatsapp_connections AS whatsapp_connection
                  ON whatsapp_connection.connection_id =
                     lead_messages.whatsapp_connection_id
                WHERE assignment.lead_id = :lead_id
                  AND assignment.user_id = :sales_person_id
                  AND assignment.unassigned_at IS NULL
                GROUP BY lead_messages.whatsapp_connection_id,
                         whatsapp_connection.display_phone_number
                ORDER BY latest_message_at DESC NULLS LAST,
                         lead_messages.whatsapp_connection_id
                """
            ),
            {"lead_id": lead_id, "sales_person_id": user["user_id"]},
        ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    return {
        "conversations": [
            {
                "connection_id": row["connection_id"],
                "display_phone_number": row["display_phone_number"],
                "label": (
                    row["display_phone_number"]
                    or "Legacy WhatsApp conversation"
                ),
                "latest_message_at": row["latest_message_at"],
            }
            for row in rows
        ]
    }


@router.get("/sales-person/leads/{lead_id}/message-window")
def sales_person_lead_message_window(
    lead_id: int,
    connection_id: int | None = Query(default=None, ge=0),
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, bool]:
    with engine.connect() as connection:
        lead = _manual_message_identity(
            connection,
            lead_id,
            int(user["user_id"]),
            connection_id=connection_id,
        )
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    return {
        "has_verified_inbound": lead["latest_inbound_at"] is not None,
        "service_window_open": bool(lead["service_window_open"]),
        "globally_opted_out": bool(lead["globally_opted_out"]),
    }


@router.get("/sales-person/leads/{lead_id}/whatsapp-templates")
def sales_person_lead_whatsapp_templates(
    lead_id: int,
    connection_id: int | None = Query(default=None, ge=0),
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        lead = _manual_message_identity(
            connection,
            lead_id,
            int(user["user_id"]),
            connection_id=connection_id,
        )
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    if lead["globally_opted_out"]:
        raise HTTPException(
            status_code=409,
            detail="The customer has opted out of WhatsApp messages",
        )
    if lead["latest_inbound_at"] is None:
        raise HTTPException(
            status_code=409,
            detail="A verified customer message is required before sending",
        )
    return {
        "templates": (
            _approved_whatsapp_templates()
            if connection_id is None or connection_id == 0
            else _approved_whatsapp_templates(connection_id)
        ),
        "service_window_open": bool(lead["service_window_open"]),
    }


def _send_manual_whatsapp_payload(
    *,
    lead_id: int,
    attempt_id: UUID,
    phone: str,
    history_message: str,
    payload: dict[str, Any],
    api_version: str,
    access_token: str,
    phone_number_id: str,
) -> dict[str, Any]:
    try:
        response = requests.post(
            f"https://graph.facebook.com/{api_version}/"
            f"{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": phone,
                **payload,
            },
            timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        logger.warning(
            "WhatsApp manual send outcome is unknown "
            "(lead_id=%s, attempt_id=%s, error_type=%s)",
            lead_id,
            attempt_id,
            type(error).__name__,
        )
        _record_manual_send_outcome(
            attempt_id,
            lead_id,
            "unknown",
            reason="whatsapp_api_outcome_unknown",
        )
        raise HTTPException(
            status_code=502,
            detail=(
                "WhatsApp send outcome is unknown; do not retry. Reconcile "
                f"attempt {attempt_id} before sending again"
            ),
        ) from error
    if not response.ok:
        definite_failure = definite_provider_rejection(response)
        outcome = "failed" if definite_failure else "unknown"
        _record_manual_send_outcome(
            attempt_id,
            lead_id,
            outcome,
            reason=(
                "whatsapp_api_rejected"
                if definite_failure
                else "whatsapp_api_outcome_unknown"
            ),
        )
        if not definite_failure:
            logger.warning(
                "WhatsApp manual send response did not establish rejection "
                "(lead_id=%s, attempt_id=%s, status_code=%s)",
                lead_id,
                attempt_id,
                getattr(response, "status_code", None),
            )
            detail = (
                "WhatsApp send outcome is unknown; do not retry. Reconcile "
                f"attempt {attempt_id} before sending again"
            )
        else:
            detail = f"WhatsApp rejected this message; attempt {attempt_id}"
        raise HTTPException(status_code=502, detail=detail)

    accepted_at = datetime.now(timezone.utc)
    provider_message_id = confirmed_provider_message_id(response)
    if provider_message_id is None:
        logger.warning(
            "WhatsApp manual send response did not confirm a provider ID "
            "(lead_id=%s, attempt_id=%s)",
            lead_id,
            attempt_id,
        )
        _record_manual_send_outcome(
            attempt_id,
            lead_id,
            "unknown",
            reason="whatsapp_acceptance_unconfirmed",
        )
        raise HTTPException(
            status_code=502,
            detail=(
                "WhatsApp send outcome is unknown; do not retry. Reconcile "
                f"attempt {attempt_id} before sending again"
            ),
        )

    stored_message = _redact_consent_token_link(history_message)
    try:
        _accepted, follow_up_scheduled = _record_manual_send_outcome(
            attempt_id,
            lead_id,
            "accepted",
            provider_message_id=provider_message_id,
            accepted_at=accepted_at,
        )
    except SQLAlchemyError as error:
        logger.exception(
            "Confirmed manual WhatsApp acceptance could not be persisted "
            "(lead_id=%s, attempt_id=%s)",
            lead_id,
            attempt_id,
        )
        try:
            _record_manual_send_outcome(
                attempt_id,
                lead_id,
                "unknown",
                reason="crm_acceptance_persistence_failed",
            )
        except SQLAlchemyError:
            logger.exception(
                "Manual WhatsApp attempt remains unresolved after database "
                "failure (lead_id=%s, attempt_id=%s)",
                lead_id,
                attempt_id,
            )
        raise HTTPException(
            status_code=502,
            detail=(
                "Meta confirmed the message, but CRM persistence is pending; "
                f"do not retry. Reconcile attempt {attempt_id}"
            ),
        ) from error

    return {
        "message": stored_message,
        "message_datetime": accepted_at.replace(tzinfo=None),
        "is_outgoing": True,
        "follow_up_scheduled": follow_up_scheduled,
        "attempt_id": str(attempt_id),
    }


@router.post("/sales-person/leads/{lead_id}/messages")
def send_sales_person_lead_message(
    lead_id: int,
    reply: WhatsAppReply,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    message = reply.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message cannot be blank")

    _require_coexistence_outbound_enabled(reply.connection_id)
    if reply.connection_id is None:
        api_version, access_token, phone_number_id = _whatsapp_api_settings()
    else:
        api_version, access_token, phone_number_id = _whatsapp_api_settings(
            connection_id=reply.connection_id,
        )

    attempt_id, phone = _begin_manual_send_attempt(
        lead_id=lead_id,
        sales_person_id=int(user["user_id"]),
        message=message,
        connection_id=reply.connection_id,
    )
    return _send_manual_whatsapp_payload(
        lead_id=lead_id,
        attempt_id=attempt_id,
        phone=phone,
        history_message=message,
        payload={
            "type": "text",
            "text": {"preview_url": False, "body": message},
        },
        api_version=api_version,
        access_token=access_token,
        phone_number_id=phone_number_id,
    )


@router.post("/sales-person/leads/{lead_id}/messages/template")
def send_sales_person_lead_template(
    lead_id: int,
    reply: WhatsAppTemplateReply,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    _require_coexistence_outbound_enabled(reply.connection_id)
    if reply.connection_id is None:
        api_version, access_token, phone_number_id = _whatsapp_api_settings()
    else:
        api_version, access_token, phone_number_id = _whatsapp_api_settings(
            connection_id=reply.connection_id,
        )
    with engine.connect() as connection:
        lead = _manual_message_identity(
            connection,
            lead_id,
            int(user["user_id"]),
            connection_id=reply.connection_id,
        )
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not assigned")
    if lead["globally_opted_out"]:
        raise HTTPException(
            status_code=409,
            detail="The customer has opted out of WhatsApp messages",
        )
    if lead["latest_inbound_at"] is None:
        raise HTTPException(
            status_code=409,
            detail="A verified customer message is required before sending",
        )

    templates = (
        _approved_whatsapp_templates()
        if reply.connection_id is None or reply.connection_id == 0
        else _approved_whatsapp_templates(reply.connection_id)
    )
    template = next(
        (
            item
            for item in templates
            if item["name"] == reply.template_name
            and item["language"] == reply.template_language
        ),
        None,
    )
    if template is None:
        raise HTTPException(
            status_code=409,
            detail="The selected WhatsApp template is not currently approved",
        )
    components = _validated_template_components(
        template,
        reply.components,
    )
    message_label = (
        f"WhatsApp template: {reply.template_name} "
        f"({reply.template_language})"
    )
    attempt_id, phone = _begin_manual_send_attempt(
        lead_id=lead_id,
        sales_person_id=int(user["user_id"]),
        message=message_label,
        message_type="template",
        template_name=reply.template_name,
        template_language=reply.template_language,
        template_components=components,
        connection_id=reply.connection_id,
    )
    return _send_manual_whatsapp_payload(
        lead_id=lead_id,
        attempt_id=attempt_id,
        phone=phone,
        history_message=message_label,
        payload={
            "type": "template",
            "template": {
                "name": reply.template_name,
                "language": {"code": reply.template_language},
                "components": components,
            },
        },
        api_version=api_version,
        access_token=access_token,
        phone_number_id=phone_number_id,
    )


@manual_send_admin_router.post(
    "/manual-send-attempts/{attempt_id}/reconcile"
)
def reconcile_manual_whatsapp_send_attempt(
    attempt_id: UUID,
    reconciliation: ManualSendAttemptReconciliation,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        attempt = connection.execute(
            text(
                """
                SELECT lead_id, status, provider_message_id
                FROM public.whatsapp_manual_send_attempts
                WHERE attempt_id = :attempt_id
                """
            ),
            {"attempt_id": attempt_id},
        ).mappings().first()
    if attempt is None:
        raise HTTPException(status_code=404, detail="Attempt not found")
    if (
        reconciliation.outcome == "accepted"
        and attempt["provider_message_id"] is not None
        and attempt["provider_message_id"]
            != reconciliation.provider_message_id
    ):
        raise HTTPException(
            status_code=409,
            detail="Attempt already has conflicting provider evidence",
        )
    if reconciliation.outcome == "failed":
        if attempt["status"] not in {"processing", "unknown", "failed"}:
            raise HTTPException(
                status_code=409,
                detail="Only unresolved attempts can be reconciled as failed",
            )
        _record_manual_send_outcome(
            attempt_id,
            int(attempt["lead_id"]),
            "failed",
            reason="operator_reconciled_definite_failure",
            reconciliation_reference=reconciliation.evidence_reference,
            reconciled_by=int(user["user_id"]),
        )
        return {"attempt_id": str(attempt_id), "status": "failed"}

    accepted_at = reconciliation.accepted_at
    assert accepted_at is not None
    if accepted_at > datetime.now(timezone.utc):
        raise HTTPException(
            status_code=422,
            detail="Acceptance time cannot be in the future",
        )
    _accepted, follow_up_scheduled = _record_manual_send_outcome(
        attempt_id,
        int(attempt["lead_id"]),
        "accepted",
        provider_message_id=reconciliation.provider_message_id,
        accepted_at=accepted_at,
        reconciliation_reference=reconciliation.evidence_reference,
        reconciled_by=int(user["user_id"]),
    )
    return {
        "attempt_id": str(attempt_id),
        "status": "accepted",
        "follow_up_scheduled": follow_up_scheduled,
    }


@manual_send_admin_router.post(
    "/leads/{lead_id}/follow-up-suppression/reset"
)
def reset_whatsapp_followup_suppression(
    lead_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.begin() as connection:
        reset = connection.execute(
            text(
                """
                SELECT public.admin_reset_whatsapp_followup_suppression(
                    :lead_id, :admin_user_id
                )
                """
            ),
            {
                "lead_id": lead_id,
                "admin_user_id": int(user["user_id"]),
            },
        ).scalar_one()
    if not reset:
        raise HTTPException(
            status_code=404,
            detail="No active WhatsApp follow-up suppression exists",
        )
    logger.info(
        "WhatsApp follow-up suppression event=admin_reset "
        "lead_id=%s admin_user_id=%s",
        lead_id,
        user["user_id"],
    )
    return {"lead_id": lead_id, "suppression": "cleared"}
