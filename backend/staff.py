"""Role-scoped staff endpoints for Business Managers and Sales Persons."""

from datetime import datetime, timezone
import logging
import os
import re
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
import requests
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import admin_user, business_manager_user, sales_person_user
from backend.config import (
    whatsapp_customer_followup_campaign_key,
    whatsapp_customer_followup_enabled,
    whatsapp_customer_followup_settings,
)
from backend.database import (
    business_manager_assignments_table,
    engine,
    lead_assignments_table,
    leads_table,
    market_sources_table,
    priority_table,
    users_table,
)
from backend.whatsapp_consent import check_customer_followup_permission
from backend.whatsapp_customer_followups import _customer_has_opted_out
from backend.whatsapp_provider import (
    confirmed_provider_message_id,
    definite_provider_rejection,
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


class WhatsAppReply(BaseModel):
    message: str = Field(min_length=1, max_length=4096)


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
        pattern=r"^[A-Za-z0-9._:-]+$",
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


def _manual_message_identity(connection: Any, lead_id: int, salesperson_id: int):
    return connection.execute(
        text(
            """
            SELECT lead.canonical_phone,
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
                  AND message.sender_e164 = regexp_replace(
                      lead.canonical_phone, '^\\+', ''
                  )
                ORDER BY message.ingested_at DESC, message.message_id DESC
                LIMIT 1
            ) AS latest ON TRUE
            WHERE assignment.lead_id = :lead_id
              AND assignment.user_id = :sales_person_id
              AND assignment.unassigned_at IS NULL
            LIMIT 1
            FOR UPDATE OF assignment, lead
            """
        ),
        {"lead_id": lead_id, "sales_person_id": salesperson_id},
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


def _begin_manual_send_attempt(
    *,
    lead_id: int,
    sales_person_id: int,
    message: str,
) -> tuple[UUID, str]:
    attempt_id = uuid4()
    stored_message = _redact_consent_token_link(message)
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
        )
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not assigned")

        canonical_phone = lead["canonical_phone"]
        if (
            canonical_phone is None
            or canonicalize_phone(canonical_phone) != canonical_phone
        ):
            raise HTTPException(
                status_code=422,
                detail="Lead does not have a valid WhatsApp phone number",
            )
        if lead["latest_inbound_at"] is None:
            raise HTTPException(
                status_code=409,
                detail="A verified customer message is required before sending",
            )
        if not lead["service_window_open"]:
            raise HTTPException(
                status_code=409,
                detail=(
                    "The WhatsApp 24-hour customer service window has expired; "
                    "no approved template is configured"
                ),
            )
        connection.execute(
            text(
                """
                INSERT INTO public.whatsapp_manual_send_attempts
                    (attempt_id, lead_id, sales_person_id, phone_e164,
                     message_text, status)
                VALUES
                    (:attempt_id, :lead_id, :sales_person_id, :phone_e164,
                     :message_text, 'processing')
                """
            ),
            {
                "attempt_id": attempt_id,
                "lead_id": lead_id,
                "sales_person_id": sales_person_id,
                "phone_e164": canonical_phone,
                "message_text": stored_message,
            },
        )
    return attempt_id, canonical_phone[1:]


def _manual_followup_config() -> tuple[str, int, int] | None:
    if not whatsapp_customer_followup_enabled():
        return None
    campaign_key = whatsapp_customer_followup_campaign_key()
    if not campaign_key:
        return None
    try:
        first_delay, second_delay, _poll, _first, _second = (
            whatsapp_customer_followup_settings()
        )
    except RuntimeError as error:
        logger.error(
            "WhatsApp customer follow-up configuration is invalid "
            "(error=%s)",
            error,
        )
        return None
    return campaign_key, first_delay, second_delay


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
    allow_followup_scheduling: bool = True,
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
        attempt = connection.execute(
            text(
                """
                SELECT lead_id, sales_person_id, phone_e164, message_text,
                       status, provider_message_id, history_recorded_at,
                       started_at
                FROM public.whatsapp_manual_send_attempts
                WHERE attempt_id = :attempt_id
                FOR UPDATE
                """
            ),
            {"attempt_id": attempt_id},
        ).mappings().first()
        if attempt is None:
            raise RuntimeError("Manual WhatsApp send attempt disappeared")

        allow_followup_scheduling = (
            allow_followup_scheduling
            and attempt["status"] == "processing"
        )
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
            connection.execute(
                text(
                    """
                    INSERT INTO public.lead_messages
                        (messages, message_datetime, message_lead_id,
                         message_sales_person_id)
                    VALUES
                        (:message, :message_datetime, :lead_id,
                         :sales_person_id)
                    """
                ),
                {
                    "message": (
                        f"{OUTGOING_MESSAGE_MARKER}{attempt['message_text']}"
                    ),
                    "message_datetime": accepted_at.replace(tzinfo=None),
                    "lead_id": attempt["lead_id"],
                    "sales_person_id": attempt["sales_person_id"],
                },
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

        can_replace_sequence = _cancel_active_manual_followups(
            connection,
            lead_id=int(attempt["lead_id"]),
            accepted_at=accepted_at,
        )
        followup_config = _manual_followup_config()
        if (
            allow_followup_scheduling
            and can_replace_sequence
            and followup_config is not None
        ):
            campaign_key, first_delay, second_delay = followup_config
            follow_up_scheduled = _schedule_manual_followups(
                connection,
                lead_id=int(attempt["lead_id"]),
                sales_person_id=int(attempt["sales_person_id"]),
                provider_message_id=provider_message_id,
                accepted_at=accepted_at,
                attempt_started_at=attempt["started_at"],
                campaign_key=campaign_key,
                first_delay=first_delay,
                second_delay=second_delay,
            )
    return True, follow_up_scheduled


def _cancel_active_manual_followups(
    connection: Any,
    *,
    lead_id: int,
    accepted_at: datetime,
) -> bool:
    active_sequence = connection.execute(
        text(
            """
            SELECT sequence_id, started_at
            FROM public.whatsapp_customer_followup_sequences
            WHERE lead_id = :lead_id AND status = 'active'
            FOR UPDATE
            """
        ),
        {"lead_id": lead_id},
    ).mappings().first()
    if (
        active_sequence is not None
        and active_sequence["started_at"] >= accepted_at
    ):
        return False

    connection.execute(
        text(
            """
            WITH cancelled_sequences AS (
                UPDATE public.whatsapp_customer_followup_sequences
                SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = :lead_id
                  AND status = 'active'
                RETURNING sequence_id
            )
            UPDATE public.whatsapp_customer_followup_stages AS stage
            SET status = 'cancelled',
                reason = 'replaced_by_manual_message',
                updated_at = CURRENT_TIMESTAMP
            WHERE stage.sequence_id IN (
                SELECT sequence_id FROM cancelled_sequences
            )
              AND stage.status IN ('pending', 'processing')
            """
        ),
        {"lead_id": lead_id},
    )
    return True


def _schedule_manual_followups(
    connection: Any,
    *,
    lead_id: int,
    sales_person_id: int,
    provider_message_id: str,
    accepted_at: datetime,
    attempt_started_at: datetime,
    campaign_key: str,
    first_delay: int,
    second_delay: int,
) -> bool:
    campaign = connection.execute(
        text(
            """
            SELECT campaign_id
            FROM public.whatsapp_consent_campaigns
            WHERE campaign_key = :campaign_key
              AND status = 'active'
              AND (starts_at IS NULL OR starts_at <= :accepted_at)
              AND (ends_at IS NULL OR ends_at > :accepted_at)
            """
        ),
        {"campaign_key": campaign_key, "accepted_at": accepted_at},
    ).mappings().first()
    if campaign is None:
        return False
    campaign_id = int(campaign["campaign_id"])

    assignment = connection.execute(
        text(
            """
            SELECT assignment.user_id, user_row.status AS user_status,
                   user_row.user_type_id
            FROM public.lead_assignments AS assignment
            JOIN public.users AS user_row
                ON user_row.user_id = assignment.user_id
            WHERE assignment.lead_id = :lead_id
              AND assignment.user_id = :sales_person_id
              AND assignment.unassigned_at IS NULL
            ORDER BY assignment.assigned_at DESC, assignment.id DESC
            LIMIT 1
            FOR UPDATE OF assignment, user_row
            """
        ),
        {"lead_id": lead_id, "sales_person_id": sales_person_id},
    ).mappings().first()
    if (
        assignment is None
        or assignment["user_status"] != 1
        or assignment["user_type_id"] != 3
    ):
        return False

    if not check_customer_followup_permission(
        connection, lead_id, campaign_id
    ).allowed:
        return False
    if _customer_has_opted_out(connection, lead_id, campaign_id):
        return False

    inbound_times = connection.execute(
        text(
            """
            SELECT
                MAX(message.provider_event_at) AS latest_event_at,
                (
                    SELECT message.provider_event_at
                    FROM public.whatsapp_processed_messages AS message
                    WHERE message.lead_id = :lead_id
                      AND message.direction = 'inbound'
                      AND message.signature_verified IS TRUE
                    ORDER BY message.ingested_at DESC, message.message_id
                    LIMIT 1
                ) AS latest_ingested_event_at,
                EXISTS (
                    SELECT 1
                    FROM public.whatsapp_processed_messages AS message
                    WHERE message.lead_id = :lead_id
                      AND message.direction = 'inbound'
                      AND message.signature_verified IS TRUE
                      AND message.ingested_at >= :attempt_started_at
                ) AS inbound_arrived_during_attempt
            FROM public.whatsapp_processed_messages AS message
            WHERE message.lead_id = :lead_id
              AND message.direction = 'inbound'
              AND message.signature_verified IS TRUE
            """
        ),
        {
            "lead_id": lead_id,
            "accepted_at": accepted_at,
            "attempt_started_at": attempt_started_at,
        },
    ).mappings().first()
    latest_inbound = inbound_times["latest_event_at"]
    if (
        latest_inbound is None
        or inbound_times["latest_ingested_event_at"] is None
        or inbound_times["inbound_arrived_during_attempt"]
        or latest_inbound >= accepted_at
    ):
        return False
    service_window_open = connection.execute(
        text(
            """
            SELECT :latest_inbound >
                :accepted_at - INTERVAL '24 hours'
            """
        ),
        {
            "latest_inbound": latest_inbound,
            "accepted_at": accepted_at,
        },
    ).scalar_one()
    if not service_window_open:
        return False

    sequence = connection.execute(
        text(
            """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, campaign_id, trigger_message_id,
                 started_at, trigger_received_at, status)
            VALUES
                (:lead_id, :sales_person_id, :campaign_id,
                 :trigger_message_id, :accepted_at, NULL, 'cancelled')
            ON CONFLICT (trigger_message_id) DO NOTHING
            RETURNING sequence_id
            """
        ),
        {
            "lead_id": lead_id,
            "sales_person_id": sales_person_id,
            "campaign_id": campaign_id,
            "trigger_message_id": provider_message_id,
            "accepted_at": accepted_at,
        },
    ).mappings().first()
    if sequence is None:
        return False
    sequence_id = sequence["sequence_id"]

    activated = connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'active', updated_at = CURRENT_TIMESTAMP
            WHERE sequence_id = :sequence_id AND status = 'cancelled'
            RETURNING sequence_id
            """
        ),
        {"sequence_id": sequence_id},
    ).mappings().first()
    if activated is None:
        raise RuntimeError("New manual WhatsApp follow-up sequence was not activated")

    stage_statement = text(
        """
        INSERT INTO public.whatsapp_customer_followup_stages
            (sequence_id, stage, due_at, status)
        VALUES (
            :sequence_id, :stage,
            :accepted_at + make_interval(mins => :delay_minutes),
            'pending'
        )
        """
    )
    for stage_number, delay_minutes in (
        (1, first_delay),
        (2, second_delay),
    ):
        connection.execute(
            stage_statement,
            {
                "sequence_id": sequence_id,
                "stage": stage_number,
                "accepted_at": accepted_at,
                "delay_minutes": delay_minutes,
            },
        )
    return True


@router.get("/business-manager/me")
def business_manager_me(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/business-manager/sales-persons")
def business_manager_sales_persons(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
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
        .where(
            business_manager_assignments_table.c.business_manager_id
            == user["user_id"],
            business_manager_assignments_table.c.unassigned_at.is_(None),
            users_table.c.user_type_id == 3,
            users_table.c.status == 1,
        )
        .order_by(users_table.c.first_name, users_table.c.last_name)
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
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
        ]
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
    return {"leads": [_lead_response(row) for row in rows]}


@router.get("/sales-person/me")
def sales_person_me(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return {"user": _person_response(user)}


@router.get("/sales-person/leads")
def sales_person_leads(
    user: dict[str, Any] = Depends(sales_person_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=50),
) -> dict[str, Any]:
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
        .where(
            lead_assignments_table.c.user_id == user["user_id"],
            lead_assignments_table.c.unassigned_at.is_(None),
        )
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
        .where(
            lead_assignments_table.c.user_id == user["user_id"],
            lead_assignments_table.c.unassigned_at.is_(None),
        )
    )
    with engine.connect() as connection:
        total_count = int(connection.execute(count_statement).scalar_one())
        rows = connection.execute(statement).mappings().all()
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
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        """
        SELECT lead_messages.messages, lead_messages.message_datetime
        FROM public.lead_assignments AS assignment
        JOIN public.leads AS lead
            ON lead.lead_id = assignment.lead_id
        LEFT JOIN public.lead_messages AS lead_messages
            ON lead_messages.message_lead_id = lead.lead_id
        WHERE assignment.lead_id = :lead_id
            AND assignment.user_id = :sales_person_id
            AND assignment.unassigned_at IS NULL
        ORDER BY lead_messages.message_datetime ASC,
                 lead_messages."message_ID" ASC
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(
            statement,
            {"lead_id": lead_id, "sales_person_id": user["user_id"]},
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


@router.post("/sales-person/leads/{lead_id}/messages")
def send_sales_person_lead_message(
    lead_id: int,
    reply: WhatsAppReply,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    message = reply.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message cannot be blank")

    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not phone_number_id or not access_token:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp Cloud API is not configured",
        )

    attempt_id, phone = _begin_manual_send_attempt(
        lead_id=lead_id,
        sales_person_id=int(user["user_id"]),
        message=message,
    )
    api_version = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
    try:
        response = requests.post(
            f"https://graph.facebook.com/{api_version}/"
            f"{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": phone,
                "type": "text",
                "text": {"preview_url": False, "body": message},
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
            detail = (
                "WhatsApp rejected this message; attempt "
                f"{attempt_id}"
            )
        raise HTTPException(
            status_code=502,
            detail=detail,
        )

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

    stored_message = _redact_consent_token_link(message)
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

    message_datetime = accepted_at.replace(tzinfo=None)
    return {
        "message": stored_message,
        "message_datetime": message_datetime,
        "is_outgoing": True,
        "follow_up_scheduled": follow_up_scheduled,
        "attempt_id": str(attempt_id),
    }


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
        allow_followup_scheduling=False,
    )
    return {
        "attempt_id": str(attempt_id),
        "status": "accepted",
        "follow_up_scheduled": follow_up_scheduled,
    }
