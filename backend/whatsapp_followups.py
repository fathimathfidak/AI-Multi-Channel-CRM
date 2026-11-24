"""Database-backed scheduling and gated sending for WhatsApp follow-ups."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import logging
import os
import re
import time
from typing import Any

from fastapi import HTTPException
import requests
from sqlalchemy import text

from backend.config import (
    whatsapp_customer_followup_campaign_id,
    whatsapp_followup_outbound_enabled,
    whatsapp_embedded_signup_enabled,
    whatsapp_followup_template,
    whatsapp_followup_test_delay_seconds,
    whatsapp_followup_test_lead_ids,
    whatsapp_followup_test_mode_enabled,
    whatsapp_followup_test_phone_numbers,
    whatsapp_followup_text,
    whatsapp_graph_api_version,
)
from backend.database import engine
from backend.whatsapp_connections import (
    connection_access_token,
    connection_settings,
)
from backend.whatsapp_consent import check_customer_followup_permission
from backend.whatsapp_phone import canonicalize_phone, mask_phone
from backend.whatsapp_provider import (
    confirmed_provider_message_id,
    definite_provider_rejection,
)


logger = logging.getLogger(__name__)
BATCH_SIZE = 100
POLL_INTERVAL_SECONDS = 30
FOLLOWUP_DELAYS = (timedelta(hours=24), timedelta(hours=48))
STALE_PROCESSING_AFTER = timedelta(minutes=15)
TEST_PROVIDER_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]+={0,2}$")
WHATSAPP_REQUEST_TIMEOUT_SECONDS = 15


class FollowupStageSkip(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class FollowupSendFailure(Exception):
    def __init__(self, outcome: str, reason: str):
        super().__init__(reason)
        self.outcome = outcome
        self.reason = reason


def schedule_followup_cycle(
    connection: Any,
    *,
    lead_id: int,
    sales_person_id: int,
    trigger_message_id: str,
    accepted_at: datetime,
    connection_id: int | None = None,
) -> bool:
    """Create two stages for a confirmed outbound message, once per provider ID."""
    if not trigger_message_id or not TEST_PROVIDER_ID_PATTERN.fullmatch(
        trigger_message_id
    ):
        raise ValueError("A valid provider message ID is required")
    if accepted_at.tzinfo is None:
        raise ValueError("Accepted outbound timestamp must be timezone-aware")
    if connection_id is not None:
        if not whatsapp_embedded_signup_enabled():
            return False
        try:
            connection_settings_row = connection_settings(connection_id)
        except LookupError:
            logger.warning(
                "WhatsApp follow-up event=schedule_suppressed "
                "lead_id=%s reason=connection_missing",
                lead_id,
            )
            return False
        if (
            connection_settings_row["status"] != "active"
            or (
                connection_settings_row["connection_type"] != "legacy"
                and connection_settings_row["followups_enabled"] is not True
            )
        ):
            logger.info(
                "WhatsApp follow-up event=schedule_suppressed "
                "lead_id=%s reason=connection_followups_disabled",
                lead_id,
            )
            return False

    suppression_exists = connection.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_customer_followup_suppressions
                WHERE lead_id = :lead_id
                  AND status = 'active'
            )
            """
        ),
        {"lead_id": lead_id},
    ).scalar_one()
    if suppression_exists:
        logger.info(
            "WhatsApp follow-up event=schedule_suppressed "
            "lead_id=%s reason=not_interested",
            lead_id,
        )
        return False

    existing_trigger = connection.execute(
        text(
            """
            SELECT sequence_id
            FROM public.whatsapp_customer_followup_sequences
            WHERE trigger_message_id = :trigger_message_id
            """
        ),
        {"trigger_message_id": trigger_message_id},
    ).first()
    if existing_trigger is not None:
        return False

    newer_attempt_sql = (
        """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_manual_send_attempts
                WHERE lead_id = :lead_id
                  AND status = 'accepted'
                  AND accepted_at > :accepted_at
                  AND whatsapp_connection_id = :connection_id
            )
        """
        if connection_id is not None
        else """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_manual_send_attempts
                WHERE lead_id = :lead_id
                  AND status = 'accepted'
                  AND accepted_at > :accepted_at
            )
        """
    )
    newer_attempt_params = {
        "lead_id": lead_id,
        "accepted_at": accepted_at,
    }
    if connection_id is not None:
        newer_attempt_params["connection_id"] = connection_id
    newer_accepted_message = connection.execute(
        text(newer_attempt_sql),
        newer_attempt_params,
    ).scalar_one()
    if newer_accepted_message:
        return False

    newer_sequence_sql = (
        """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_customer_followup_sequences
                WHERE lead_id = :lead_id
                  AND status = 'active'
                  AND started_at > :accepted_at
                  AND whatsapp_connection_id = :connection_id
            )
        """
        if connection_id is not None
        else """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_customer_followup_sequences
                WHERE lead_id = :lead_id
                  AND status = 'active'
                  AND started_at > :accepted_at
            )
        """
    )
    newer_sequence_params = {
        "lead_id": lead_id,
        "accepted_at": accepted_at,
    }
    if connection_id is not None:
        newer_sequence_params["connection_id"] = connection_id
    newer_active_sequence = connection.execute(
        text(newer_sequence_sql),
        newer_sequence_params,
    ).scalar_one()
    if newer_active_sequence:
        return False

    newer_reply_sql = (
        """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_processed_messages AS message
                JOIN public.leads AS lead
                  ON lead.lead_id = message.lead_id
                WHERE message.lead_id = :lead_id
                  AND message.direction = 'inbound'
                  AND message.signature_verified IS TRUE
                  AND message.whatsapp_connection_id = :connection_id
                  AND regexp_replace(
                      message.sender_e164, '[^0-9]', '', 'g'
                  ) = regexp_replace(
                      COALESCE(lead.canonical_phone, lead.phone),
                      '[^0-9]', '', 'g'
                  )
                  AND (
                      message.provider_event_at >= :accepted_at
                      OR (
                          message.provider_event_at IS NULL
                          AND message.ingested_at >= :accepted_at
                      )
                  )
            )
        """
        if connection_id is not None
        else """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_processed_messages AS message
                JOIN public.leads AS lead
                  ON lead.lead_id = message.lead_id
                WHERE message.lead_id = :lead_id
                  AND message.direction = 'inbound'
                  AND message.signature_verified IS TRUE
                  AND regexp_replace(
                      message.sender_e164, '[^0-9]', '', 'g'
                  ) = regexp_replace(
                      COALESCE(lead.canonical_phone, lead.phone),
                      '[^0-9]', '', 'g'
                  )
                  AND (
                      message.provider_event_at >= :accepted_at
                      OR (
                          message.provider_event_at IS NULL
                          AND message.ingested_at >= :accepted_at
                      )
                  )
            )
        """
    )
    newer_reply_params = {"lead_id": lead_id, "accepted_at": accepted_at}
    if connection_id is not None:
        newer_reply_params["connection_id"] = connection_id
    newer_customer_reply = connection.execute(
        text(newer_reply_sql),
        newer_reply_params,
    ).scalar_one()
    if newer_customer_reply:
        return False

    active_scope = (
        "AND whatsapp_connection_id = :connection_id"
        if connection_id is not None
        else ""
    )
    active_scope_params = {"lead_id": lead_id}
    if connection_id is not None:
        active_scope_params["connection_id"] = connection_id
    connection.execute(
        text(
            f"""
            WITH active_sequences AS (
                SELECT sequence_id
                FROM public.whatsapp_customer_followup_sequences
                WHERE lead_id = :lead_id
                  AND status = 'active'
                  {active_scope}
            )
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'cancelled',
                reason = 'replaced_by_new_outbound',
                updated_at = clock_timestamp()
            WHERE sequence_id IN (SELECT sequence_id FROM active_sequences)
              AND status IN ('pending', 'processing')
            """
        ),
        active_scope_params,
    )
    connection.execute(
        text(
            f"""
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'cancelled',
                updated_at = clock_timestamp()
            WHERE lead_id = :lead_id
              AND status = 'active'
              {active_scope}
            """
        ),
        active_scope_params,
    )
    campaign_id = whatsapp_customer_followup_campaign_id()
    if campaign_id is not None:
        campaign_exists = connection.execute(
            text(
                """
                SELECT campaign_id
                FROM public.whatsapp_consent_campaigns
                WHERE campaign_id = :campaign_id
                """
            ),
            {"campaign_id": campaign_id},
        ).scalar_one_or_none()
        if campaign_exists is None:
            logger.warning(
                "WhatsApp follow-up event=schedule_campaign_missing "
                "lead_id=%s campaign_id=%s",
                lead_id,
                campaign_id,
            )
            campaign_id = None

    sequence_sql = (
        """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, trigger_message_id, status,
                 started_at, campaign_id, whatsapp_connection_id)
            VALUES
                (:lead_id, :sales_person_id, :trigger_message_id,
                 'active', :accepted_at, :campaign_id, :connection_id)
            ON CONFLICT (trigger_message_id) DO NOTHING
            RETURNING sequence_id
        """
        if connection_id is not None
        else """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, trigger_message_id, status,
                 started_at, campaign_id)
            VALUES
                (:lead_id, :sales_person_id, :trigger_message_id,
                 'active', :accepted_at, :campaign_id)
            ON CONFLICT (trigger_message_id) DO NOTHING
            RETURNING sequence_id
        """
    )
    sequence_params = {
        "lead_id": lead_id,
        "sales_person_id": sales_person_id,
        "trigger_message_id": trigger_message_id,
        "accepted_at": accepted_at,
        "campaign_id": campaign_id,
    }
    if connection_id is not None:
        sequence_params["connection_id"] = connection_id
    sequence = connection.execute(
        text(sequence_sql),
        sequence_params,
    ).mappings().first()
    if sequence is None:
        return False

    delays = _followup_delays(connection, lead_id)
    for stage_number, delay in enumerate(delays, start=1):
        connection.execute(
            text(
                """
                INSERT INTO public.whatsapp_customer_followup_stages
                    (sequence_id, stage, due_at, status)
                VALUES
                    (:sequence_id, :stage, :due_at, 'pending')
                ON CONFLICT (sequence_id, stage) DO NOTHING
                """
            ),
            {
                "sequence_id": sequence["sequence_id"],
                "stage": stage_number,
                "due_at": accepted_at + delay,
            },
        )
    logger.info(
        "WhatsApp follow-up event=scheduled lead_id=%s sequence_id=%s "
        "campaign_id=%s mode=%s stage_count=%s",
        lead_id,
        sequence["sequence_id"],
        campaign_id,
        "test" if delays != FOLLOWUP_DELAYS else "production",
        len(delays),
    )
    return True


def _followup_delays(
    connection: Any,
    lead_id: int,
) -> tuple[timedelta, timedelta]:
    if not whatsapp_followup_test_mode_enabled():
        return FOLLOWUP_DELAYS
    test_lead_ids = whatsapp_followup_test_lead_ids()
    test_phone_numbers = whatsapp_followup_test_phone_numbers()
    if lead_id not in test_lead_ids or not test_phone_numbers:
        return FOLLOWUP_DELAYS

    lead = connection.execute(
        text(
            """
            SELECT canonical_phone, phone
            FROM public.leads
            WHERE lead_id = :lead_id
            """
        ),
        {"lead_id": lead_id},
    ).mappings().first()
    if lead is None:
        return FOLLOWUP_DELAYS
    stored_phone = lead["canonical_phone"] or lead["phone"]
    phone = canonicalize_phone(stored_phone)
    if (
        phone is None
        or (
            lead["canonical_phone"] is not None
            and phone != lead["canonical_phone"]
        )
        or phone not in test_phone_numbers
    ):
        return FOLLOWUP_DELAYS

    delay = timedelta(seconds=whatsapp_followup_test_delay_seconds())
    return delay, delay * 2


def cancel_followups_for_customer_reply(
    cursor: Any,
    *,
    lead_id: int,
    inbound_at: datetime,
    reason: str = "customer_replied",
    connection_id: int | None = None,
) -> int:
    """Cancel cycles begun no later than a linked, verified customer reply."""
    scoped_sql = (
        """
        WITH cancelled_sequences AS (
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'cancelled',
                updated_at = clock_timestamp()
            WHERE lead_id = %(lead_id)s
              AND whatsapp_connection_id = %(connection_id)s
              AND status = 'active'
              AND started_at <= %(inbound_at)s
            RETURNING sequence_id
        )
        UPDATE public.whatsapp_customer_followup_stages AS stage
        SET status = 'cancelled',
            reason = %(reason)s,
            updated_at = clock_timestamp()
        WHERE stage.sequence_id IN (
            SELECT sequence_id FROM cancelled_sequences
        )
          AND stage.status IN ('pending', 'processing')
        RETURNING stage.stage_id
        """
        if connection_id is not None
        else """
        WITH cancelled_sequences AS (
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'cancelled',
                updated_at = clock_timestamp()
            WHERE lead_id = %(lead_id)s
              AND status = 'active'
              AND started_at <= %(inbound_at)s
            RETURNING sequence_id
        )
        UPDATE public.whatsapp_customer_followup_stages AS stage
        SET status = 'cancelled',
            reason = %(reason)s,
            updated_at = clock_timestamp()
        WHERE stage.sequence_id IN (
            SELECT sequence_id FROM cancelled_sequences
        )
          AND stage.status IN ('pending', 'processing')
        RETURNING stage.stage_id
        """
    )
    parameters = {
        "lead_id": lead_id,
        "inbound_at": inbound_at,
        "reason": reason,
    }
    if connection_id is not None:
        parameters["connection_id"] = connection_id
    cursor.execute(scoped_sql, parameters)
    rows = cursor.fetchall()
    return len(rows)


def _stage_statement(
    where_clause: str,
    *,
    order_limit_lock: str = "",
):
    connection_id_column = (
        "followup_sequence.whatsapp_connection_id"
        if whatsapp_embedded_signup_enabled()
        else "NULL::BIGINT"
    )
    latest_connection_condition = (
        "AND message.whatsapp_connection_id = "
        "followup_sequence.whatsapp_connection_id"
        if whatsapp_embedded_signup_enabled()
        else ""
    )
    return text(
        f"""
        SELECT stage.stage_id,
               stage.sequence_id,
               stage.stage,
               stage.due_at,
               stage.status AS stage_status,
               followup_sequence.lead_id,
               followup_sequence.sales_person_id,
               followup_sequence.campaign_id,
               {connection_id_column} AS whatsapp_connection_id,
               followup_sequence.trigger_message_id,
               followup_sequence.started_at,
               lead.phone,
               lead.canonical_phone,
               COALESCE(
                   latest.provider_event_at,
                   latest.ingested_at
               ) AS latest_inbound_at,
               latest.message_id AS latest_inbound_message_id,
               EXISTS (
                   SELECT 1
                   FROM public.lead_assignments AS assignment
                   JOIN public.users AS salesperson
                     ON salesperson.user_id = assignment.user_id
                   WHERE assignment.lead_id = followup_sequence.lead_id
                     AND assignment.user_id =
                         followup_sequence.sales_person_id
                     AND assignment.unassigned_at IS NULL
                     AND salesperson.status = 1
                     AND salesperson.user_type_id = 3
               ) AS assignment_is_active,
               EXISTS (
                   SELECT 1
                   FROM public.whatsapp_customer_followup_suppressions
                       AS suppression
                   WHERE suppression.lead_id = followup_sequence.lead_id
                     AND suppression.status = 'active'
               ) AS suppression_is_active,
               EXISTS (
                   SELECT 1
                   FROM public.whatsapp_consent_global_opt_outs AS opt_out
                   WHERE opt_out.lead_id = followup_sequence.lead_id
                     AND opt_out.phone_e164 = regexp_replace(
                         COALESCE(lead.canonical_phone, lead.phone),
                         '[^0-9]', '', 'g'
                     )
               ) AS globally_opted_out
        FROM public.whatsapp_customer_followup_stages AS stage
        JOIN public.whatsapp_customer_followup_sequences AS followup_sequence
          ON followup_sequence.sequence_id = stage.sequence_id
        LEFT JOIN public.leads AS lead
          ON lead.lead_id = followup_sequence.lead_id
        LEFT JOIN LATERAL (
            SELECT message.provider_event_at,
                   message.ingested_at,
                   message.message_id
            FROM public.whatsapp_processed_messages AS message
            WHERE message.lead_id = followup_sequence.lead_id
              AND message.direction = 'inbound'
              AND message.signature_verified IS TRUE
              {latest_connection_condition}
              AND regexp_replace(
                  message.sender_e164, '[^0-9]', '', 'g'
              ) = regexp_replace(
                  COALESCE(lead.canonical_phone, lead.phone),
                  '[^0-9]', '', 'g'
              )
            ORDER BY COALESCE(
                         message.provider_event_at,
                         message.ingested_at
                     ) DESC,
                     message.message_id DESC
            LIMIT 1
        ) AS latest ON TRUE
        {where_clause}
        {order_limit_lock}
        """
    )


def _due_stages_statement():
    return _stage_statement(
        """
        WHERE stage.status = 'pending'
          AND stage.due_at <= :now
          AND followup_sequence.status = 'active'
          AND (
              :after_due_at IS NULL
              OR (stage.due_at, stage.stage_id) >
                 (:after_due_at, :after_stage_id)
          )
        """,
        order_limit_lock="""
        ORDER BY stage.due_at, stage.stage_id
        LIMIT :batch_size
        FOR UPDATE OF stage SKIP LOCKED
        """,
    )


def _claimed_stage_statement():
    return _stage_statement(
        """
        WHERE stage.stage_id = :stage_id
          AND stage.status = 'processing'
          AND followup_sequence.status = 'active'
        """,
        order_limit_lock="FOR UPDATE OF stage",
    )


def _cancel_due_sequence(connection: Any, sequence_id: int, reason: str) -> None:
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'cancelled',
                reason = :reason,
                updated_at = clock_timestamp()
            WHERE sequence_id = :sequence_id
              AND status IN ('pending', 'processing')
            """
        ),
        {"sequence_id": sequence_id, "reason": reason},
    )
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'cancelled',
                updated_at = clock_timestamp()
            WHERE sequence_id = :sequence_id
              AND status = 'active'
            """
        ),
        {"sequence_id": sequence_id},
    )
    logger.info(
        "WhatsApp follow-up event=sequence_cancelled "
        "sequence_id=%s reason=%s",
        sequence_id,
        reason,
    )


def _finish_stage(
    engine_instance: Any,
    *,
    stage_id: int,
    sequence_id: int,
    outcome: str,
    provider_message_id: str | None,
    reason: str | None,
    template: dict[str, str] | None = None,
) -> None:
    with engine_instance.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE public.whatsapp_customer_followup_stages
                SET status = :status,
                    provider_message_id = :provider_message_id,
                    accepted_at = CASE
                        WHEN :status = 'sent' THEN clock_timestamp()
                        ELSE accepted_at
                    END,
                    reason = :reason,
                template_name = :template_name,
                template_language = :template_language,
                template_approval_reference =
                    :template_approval_reference,
                    updated_at = clock_timestamp()
                WHERE stage_id = :stage_id
                  AND status = 'processing'
                RETURNING stage
                """
            ),
            {
                "stage_id": stage_id,
                "status": outcome,
                "provider_message_id": provider_message_id,
                "reason": reason,
                "template_name": template.get("name") if template else None,
                "template_language": (
                    template.get("language") if template else None
                ),
                "template_approval_reference": (
                    template.get("approval_reference") if template else None
                ),
            },
        ).first()
        if result is not None and result[0] == 2 and outcome == "sent":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = clock_timestamp()
                    WHERE sequence_id = :sequence_id
                      AND status = 'active'
                    """
                ),
                {"sequence_id": sequence_id},
            )
    logger.info(
        "WhatsApp follow-up event=stage_finished stage_id=%s "
        "sequence_id=%s outcome=%s reason=%s",
        stage_id,
        sequence_id,
        outcome,
        reason or "none",
    )


def _recipient_phone(stage: dict[str, Any]) -> str | None:
    canonical_phone = stage.get("canonical_phone")
    raw_phone = canonical_phone or stage.get("phone")
    phone = canonicalize_phone(raw_phone)
    if phone is None:
        return None
    if canonical_phone is not None and phone != canonical_phone:
        return None
    return phone


def _stage_ineligibility(
    connection: Any,
    stage: dict[str, Any],
    *,
    now: datetime,
    test_sender: bool,
) -> tuple[str, bool] | None:
    inbound_at = stage.get("latest_inbound_at")
    if stage.get("latest_inbound_message_id") is not None and (
        inbound_at is None or inbound_at >= stage["started_at"]
    ):
        return "customer_replied", True
    if stage.get("suppression_is_active"):
        return "customer_not_interested", True
    if stage.get("globally_opted_out"):
        return "customer_opted_out_globally", True
    if not stage.get("assignment_is_active"):
        return "sales_person_assignment_inactive", True

    phone = _recipient_phone(stage)
    if phone is None:
        return "invalid_lead_whatsapp_phone", True
    stage["recipient_phone"] = phone

    test_mode = whatsapp_followup_test_mode_enabled()
    if test_mode and not test_sender:
        test_lead_ids = whatsapp_followup_test_lead_ids()
        test_phone_numbers = whatsapp_followup_test_phone_numbers()
        if (
            stage["lead_id"] not in test_lead_ids
            or phone not in test_phone_numbers
        ):
            return "test_mode_allowlist_mismatch", True

    campaign_id = stage.get("campaign_id")
    if campaign_id is None:
        return "customer_consent_campaign_not_configured", True
    permission = check_customer_followup_permission(
        connection,
        int(stage["lead_id"]),
        int(campaign_id),
    )
    logger.info(
        "WhatsApp follow-up event=permission_checked lead_id=%s "
        "campaign_id=%s allowed=%s reason=%s",
        stage["lead_id"],
        campaign_id,
        permission.allowed,
        permission.reason,
    )
    if not permission.allowed:
        return f"consent_{permission.reason}", True
    return None


def _service_window_open(stage: dict[str, Any], now: datetime) -> bool:
    inbound_at = stage.get("latest_inbound_at")
    return bool(
        inbound_at is not None
        and inbound_at <= now
        and inbound_at > now - timedelta(hours=24)
    )


def _build_followup_message(
    stage: dict[str, Any],
    *,
    now: datetime,
) -> tuple[dict[str, Any], dict[str, str] | None]:
    if _service_window_open(stage, now):
        try:
            message = whatsapp_followup_text(int(stage["stage"]))
        except RuntimeError as error:
            raise FollowupStageSkip("text_configuration_invalid") from error
        if message is None:
            raise FollowupStageSkip("text_message_not_configured")
        return {
            "type": "text",
            "text": {"preview_url": False, "body": message},
        }, None

    try:
        template_settings = whatsapp_followup_template(int(stage["stage"]))
    except RuntimeError as error:
        raise FollowupStageSkip("template_configuration_invalid") from error
    if template_settings is None:
        raise FollowupStageSkip("approved_template_not_configured")

    try:
        from backend.staff import (
            _approved_whatsapp_templates,
            _validated_template_components,
        )

        approved_templates = _approved_whatsapp_templates()
    except HTTPException as error:
        logger.warning(
            "WhatsApp follow-up event=template_lookup_failed "
            "stage_id=%s status_code=%s",
            stage["stage_id"],
            error.status_code,
        )
        raise FollowupStageSkip("approved_template_lookup_failed") from error

    template = next(
        (
            candidate
            for candidate in approved_templates
            if candidate.get("name") == template_settings["name"]
            and candidate.get("language") == template_settings["language"]
            and candidate.get("status") == "APPROVED"
        ),
        None,
    )
    if template is None:
        raise FollowupStageSkip("configured_template_not_approved")
    try:
        components = _validated_template_components(
            template,
            template_settings["components"],
        )
    except HTTPException as error:
        raise FollowupStageSkip("template_parameters_invalid") from error

    template_audit = {
        "name": str(template_settings["name"]),
        "language": str(template_settings["language"]),
        "approval_reference": str(
            template_settings["approval_reference"]
        ),
    }
    logger.info(
        "WhatsApp follow-up event=template_selected stage_id=%s "
        "template_name=%s template_language=%s",
        stage["stage_id"],
        template_audit["name"],
        template_audit["language"],
    )
    return {
        "type": "template",
        "template": {
            "name": template_audit["name"],
            "language": {"code": template_audit["language"]},
            "components": components,
        },
    }, template_audit


def _send_whatsapp_followup_stage(stage: dict[str, Any]) -> str:
    connection_id = stage.get("whatsapp_connection_id")
    if connection_id is None:
        access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
        phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    else:
        try:
            connection = connection_settings(int(connection_id))
            if (
                connection["status"] != "active"
                or (
                    connection["connection_type"] != "legacy"
                    and connection["followups_enabled"] is not True
                )
            ):
                raise FollowupStageSkip("connection_followups_disabled")
            access_token = connection_access_token(int(connection_id))
            phone_number_id = connection["phone_number_id"]
        except (LookupError, RuntimeError, ValueError) as error:
            raise FollowupStageSkip("whatsapp_connection_unavailable") from error
    try:
        api_version = whatsapp_graph_api_version()
    except RuntimeError as error:
        raise FollowupStageSkip("whatsapp_api_not_configured") from error
    if not access_token or not phone_number_id:
        raise FollowupStageSkip("whatsapp_api_not_configured")

    payload = stage["outbound_payload"]
    logger.info(
        "WhatsApp follow-up event=send_attempt stage_id=%s lead_id=%s "
        "message_type=%s",
        stage["stage_id"],
        stage["lead_id"],
        payload["type"],
    )
    try:
        response = requests.post(
            f"https://graph.facebook.com/{api_version}/"
            f"{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": stage["recipient_phone"][1:],
                **payload,
            },
            timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        logger.warning(
            "WhatsApp follow-up event=send_outcome_unknown "
            "stage_id=%s error_type=%s",
            stage["stage_id"],
            type(error).__name__,
        )
        raise FollowupSendFailure(
            "unknown",
            "whatsapp_api_outcome_unknown",
        ) from error

    if not response.ok:
        definite_failure = definite_provider_rejection(response)
        outcome = "failed" if definite_failure else "unknown"
        reason = (
            "whatsapp_api_rejected"
            if definite_failure
            else "whatsapp_api_outcome_unknown"
        )
        logger.warning(
            "WhatsApp follow-up event=send_%s stage_id=%s "
            "status_code=%s",
            outcome,
            stage["stage_id"],
            getattr(response, "status_code", None),
        )
        raise FollowupSendFailure(outcome, reason)

    provider_message_id = confirmed_provider_message_id(response)
    if provider_message_id is None:
        logger.warning(
            "WhatsApp follow-up event=acceptance_unconfirmed stage_id=%s",
            stage["stage_id"],
        )
        raise FollowupSendFailure(
            "unknown",
            "whatsapp_acceptance_unconfirmed",
        )
    logger.info(
        "WhatsApp follow-up event=meta_accepted stage_id=%s lead_id=%s",
        stage["stage_id"],
        stage["lead_id"],
    )
    return provider_message_id


def _run_whatsapp_followup_job(
    *,
    engine_instance: Any,
    now: datetime,
    test_sender: Callable[[dict[str, Any]], str] | None = None,
) -> dict[str, int]:
    if now.tzinfo is None:
        raise ValueError("Worker time must be timezone-aware")
    summary = {
        "due_checked": 0,
        "cancelled_replied": 0,
        "cancelled_unassigned": 0,
        "cancelled_suppressed": 0,
        "cancelled_opted_out": 0,
        "skipped": 0,
        "deferred_outbound_disabled": 0,
        "deferred_test_mode_allowlist": 0,
        "sends_accepted": 0,
        "sends_failed": 0,
        "sends_unknown": 0,
        "stale_claims_marked_unknown": 0,
    }
    claimed: list[dict[str, Any]] = []
    with engine_instance.begin() as connection:
        stale_claims = connection.execute(
            text(
                """
                UPDATE public.whatsapp_customer_followup_stages
                SET status = 'unknown',
                    reason = 'stale_processing_claim_outcome_unknown',
                    updated_at = clock_timestamp()
                WHERE status = 'processing'
                  AND attempted_at <= :stale_before
                RETURNING stage_id
                """
            ),
            {"stale_before": now - STALE_PROCESSING_AFTER},
        ).all()
        summary["stale_claims_marked_unknown"] = len(stale_claims)
        after_due_at = None
        after_stage_id = None
        while True:
            due_stages = connection.execute(
                _due_stages_statement(),
                {
                    "now": now,
                    "batch_size": BATCH_SIZE,
                    "after_due_at": after_due_at,
                    "after_stage_id": after_stage_id,
                },
            ).mappings().all()
            summary["due_checked"] += len(due_stages)
            for stage in due_stages:
                send_enabled = (
                    test_sender is not None
                    or whatsapp_followup_test_mode_enabled()
                    or whatsapp_followup_outbound_enabled()
                )
                if not send_enabled:
                    summary["deferred_outbound_disabled"] += 1
                    logger.info(
                        "WhatsApp follow-up event=stage_deferred "
                        "stage_id=%s reason=outbound_disabled",
                        stage["stage_id"],
                    )
                    continue

                ineligible = _stage_ineligibility(
                    connection,
                    dict(stage),
                    now=now,
                    test_sender=test_sender is not None,
                )
                if ineligible is not None:
                    reason, cancel_sequence = ineligible
                    if reason == "test_mode_allowlist_mismatch":
                        summary["deferred_test_mode_allowlist"] += 1
                        logger.info(
                            "WhatsApp follow-up event=stage_deferred "
                            "stage_id=%s reason=%s",
                            stage["stage_id"],
                            reason,
                        )
                        continue
                    if cancel_sequence:
                        _cancel_due_sequence(
                            connection,
                            stage["sequence_id"],
                            reason,
                        )
                    else:
                        logger.warning(
                            "WhatsApp follow-up event=stage_skipped "
                            "stage_id=%s reason=%s",
                            stage["stage_id"],
                            reason,
                        )
                        _skip_pending_stage(
                            connection,
                            int(stage["stage_id"]),
                            reason,
                        )
                        summary["skipped"] += 1
                    if reason == "customer_replied":
                        summary["cancelled_replied"] += 1
                    elif reason == "sales_person_assignment_inactive":
                        summary["cancelled_unassigned"] += 1
                    elif reason == "customer_not_interested":
                        summary["cancelled_suppressed"] += 1
                    elif reason == "customer_opted_out_globally":
                        summary["cancelled_opted_out"] += 1
                    continue

                claimed_result = connection.execute(
                    text(
                        """
                        UPDATE public.whatsapp_customer_followup_stages
                        SET status = 'processing',
                            attempted_at = :now,
                            attempts = attempts + 1,
                            reason = NULL,
                            updated_at = clock_timestamp()
                        WHERE stage_id = :stage_id
                          AND status = 'pending'
                        RETURNING stage_id
                        """
                    ),
                    {"stage_id": stage["stage_id"], "now": now},
                ).first()
                if claimed_result is not None:
                    claimed.append(dict(stage))

            if not due_stages:
                break
            after_due_at = due_stages[-1]["due_at"]
            after_stage_id = due_stages[-1]["stage_id"]
            if len(due_stages) < BATCH_SIZE:
                break

    for stage in claimed:
        template_audit = None
        try:
            outbound_payload, template_audit = _build_followup_message(
                stage,
                now=now,
            )
            stage["outbound_payload"] = outbound_payload
        except FollowupStageSkip as error:
            _finish_stage(
                engine_instance,
                stage_id=stage["stage_id"],
                sequence_id=stage["sequence_id"],
                outcome="skipped",
                provider_message_id=None,
                reason=error.reason,
            )
            summary["skipped"] += 1
            logger.warning(
                "WhatsApp follow-up event=stage_skipped stage_id=%s "
                "reason=%s",
                stage["stage_id"],
                error.reason,
            )
            continue
        except Exception as error:
            logger.exception(
                "WhatsApp follow-up event=message_preparation_failed "
                "stage_id=%s",
                stage["stage_id"],
            )
            _finish_stage(
                engine_instance,
                stage_id=stage["stage_id"],
                sequence_id=stage["sequence_id"],
                outcome="skipped",
                provider_message_id=None,
                reason=f"message_preparation_failed:{type(error).__name__}",
            )
            summary["skipped"] += 1
            continue

        with engine_instance.begin() as connection:
            current = connection.execute(
                _claimed_stage_statement(),
                {"stage_id": stage["stage_id"]},
            ).mappings().first()
            if current is None:
                logger.info(
                    "WhatsApp follow-up event=send_suppressed "
                    "stage_id=%s reason=stage_no_longer_active",
                    stage["stage_id"],
                )
                continue
            current_stage = dict(current)
            ineligible = _stage_ineligibility(
                connection,
                current_stage,
                now=now,
                test_sender=test_sender is not None,
            )
            if ineligible is not None:
                reason, cancel_sequence = ineligible
                if reason == "test_mode_allowlist_mismatch":
                    connection.execute(
                        text(
                            """
                            UPDATE public.whatsapp_customer_followup_stages
                            SET status = 'pending',
                                attempted_at = NULL,
                                attempts = GREATEST(attempts - 1, 0),
                                reason = :reason,
                                updated_at = clock_timestamp()
                            WHERE stage_id = :stage_id
                              AND status = 'processing'
                            """
                        ),
                        {
                            "stage_id": current_stage["stage_id"],
                            "reason": reason,
                        },
                    )
                    summary["deferred_test_mode_allowlist"] += 1
                    logger.info(
                        "WhatsApp follow-up event=stage_deferred "
                        "stage_id=%s reason=%s",
                        current_stage["stage_id"],
                        reason,
                    )
                    continue
                if cancel_sequence:
                    _cancel_due_sequence(
                        connection,
                        current_stage["sequence_id"],
                        reason,
                    )
                else:
                    connection.execute(
                        text(
                            """
                            UPDATE public.whatsapp_customer_followup_stages
                            SET status = 'skipped',
                                reason = :reason,
                                updated_at = clock_timestamp()
                            WHERE stage_id = :stage_id
                              AND status = 'processing'
                            """
                        ),
                        {
                            "stage_id": current_stage["stage_id"],
                            "reason": reason,
                        },
                    )
                    summary["skipped"] += 1
                if reason == "customer_replied":
                    summary["cancelled_replied"] += 1
                elif reason == "sales_person_assignment_inactive":
                    summary["cancelled_unassigned"] += 1
                elif reason == "customer_not_interested":
                    summary["cancelled_suppressed"] += 1
                elif reason == "customer_opted_out_globally":
                    summary["cancelled_opted_out"] += 1
                continue
            stage.update(current_stage)
            stage["outbound_payload"] = outbound_payload

        try:
            provider_message_id = (
                test_sender(stage)
                if test_sender is not None
                else _send_whatsapp_followup_stage(stage)
            )
            if (
                not isinstance(provider_message_id, str)
                or not TEST_PROVIDER_ID_PATTERN.fullmatch(
                    provider_message_id
                )
            ):
                raise ValueError("Test sender returned invalid provider ID")
        except FollowupSendFailure as error:
            _finish_stage(
                engine_instance,
                stage_id=stage["stage_id"],
                sequence_id=stage["sequence_id"],
                outcome=error.outcome,
                provider_message_id=None,
                reason=error.reason,
                template=template_audit,
            )
            if error.outcome == "failed":
                summary["sends_failed"] += 1
            else:
                summary["sends_unknown"] += 1
            continue
        except Exception as error:
            logger.exception(
                "WhatsApp follow-up event=send_outcome_unknown "
                "stage_id=%s",
                stage["stage_id"],
            )
            _finish_stage(
                engine_instance,
                stage_id=stage["stage_id"],
                sequence_id=stage["sequence_id"],
                outcome="unknown",
                provider_message_id=None,
                reason=f"send_outcome_unknown:{type(error).__name__}",
                template=template_audit,
            )
            summary["sends_unknown"] += 1
            continue

        _finish_stage(
            engine_instance,
            stage_id=stage["stage_id"],
            sequence_id=stage["sequence_id"],
            outcome="sent",
            provider_message_id=provider_message_id,
            reason=None,
            template=template_audit,
        )
        summary["sends_accepted"] += 1
    return summary


def _skip_pending_stage(
    connection: Any,
    stage_id: int,
    reason: str,
) -> None:
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'skipped',
                reason = :reason,
                updated_at = clock_timestamp()
            WHERE stage_id = :stage_id
              AND status = 'pending'
            """
        ),
        {"stage_id": stage_id, "reason": reason},
    )


def run_whatsapp_followup_job(
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Inspect due work and send only when an explicit safe mode is enabled."""
    return _run_whatsapp_followup_job(
        engine_instance=engine,
        now=now or datetime.now(timezone.utc),
    )


def _run_whatsapp_followup_job_with_test_sender(
    test_sender: Callable[[dict[str, Any]], str],
    *,
    engine_instance: Any,
    now: datetime,
) -> dict[str, int]:
    """Test-only hook; the production worker never supplies a fake sender."""
    return _run_whatsapp_followup_job(
        engine_instance=engine_instance,
        now=now,
        test_sender=test_sender,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    test_mode = whatsapp_followup_test_mode_enabled()
    if test_mode and (
        not whatsapp_followup_test_lead_ids()
        or not whatsapp_followup_test_phone_numbers()
    ):
        raise RuntimeError(
            "WhatsApp follow-up test mode requires both test lead IDs "
            "and E.164 phone numbers"
        )
    if test_mode:
        whatsapp_followup_test_delay_seconds()
    logger.info(
        "WhatsApp follow-up worker started outbound_enabled=%s test_mode=%s",
        whatsapp_followup_outbound_enabled(),
        test_mode,
    )
    while True:
        try:
            summary = run_whatsapp_followup_job()
            logger.info("WhatsApp follow-up worker tick: %s", summary)
        except Exception:
            logger.exception("WhatsApp follow-up worker tick failed")
        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
