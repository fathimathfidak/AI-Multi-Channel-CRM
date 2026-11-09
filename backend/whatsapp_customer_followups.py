"""Send policy-checked, fixed-text WhatsApp customer follow-ups."""

import argparse
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from sqlalchemy import text

from backend.config import (
    WhatsAppApprovedTemplate,
    whatsapp_customer_followup_approved_template,
    whatsapp_customer_followup_enabled,
    whatsapp_customer_followup_settings,
)
from backend.database import engine
from backend.whatsapp_consent import check_customer_followup_permission
from backend.whatsapp_provider import (
    confirmed_provider_message_id,
    definite_provider_rejection,
)
from backend.whatsapp_phone import canonicalize_phone


logger = logging.getLogger(__name__)
WHATSAPP_REQUEST_TIMEOUT_SECONDS = 15
BATCH_SIZE = 100
CUSTOMER_SERVICE_WINDOW_HOURS = 24
STALE_CLAIM_MINUTES = 5
EXPECTED_ALEMBIC_REVISION = "20261107_31"
OPERATIONAL_ALERT_TIMEOUT_SECONDS = 5
PROCESS_HEARTBEAT_MINIMUM_STALE_SECONDS = 180
OUTGOING_MESSAGE_MARKER = "[[crm-sales-person-outgoing-v1]]"
WORKER_READINESS_SQL = """
    SELECT sequence.sequence_id, stage.stage_id, lead.canonical_phone,
           assignment.user_id, user_row.status, inbound.provider_event_at,
           inbound.signature_verified, inbound.sender_e164, campaign.campaign_id,
           consent.event_id, opt_out.opt_out_id, history.message_lead_id
    FROM public.whatsapp_customer_followup_sequences AS sequence
    JOIN public.whatsapp_customer_followup_stages AS stage
      ON stage.sequence_id = sequence.sequence_id
    JOIN public.leads AS lead
      ON lead.lead_id = sequence.lead_id
    LEFT JOIN public.lead_assignments AS assignment ON false
    LEFT JOIN public.users AS user_row ON false
    LEFT JOIN public.whatsapp_processed_messages AS inbound ON false
    LEFT JOIN public.whatsapp_consent_campaigns AS campaign ON false
    LEFT JOIN public.whatsapp_consent_events AS consent ON false
    LEFT JOIN public.whatsapp_consent_global_opt_outs AS opt_out ON false
    LEFT JOIN public.lead_messages AS history ON false
    LEFT JOIN public.whatsapp_manual_send_attempts AS manual_attempt ON false
    LIMIT 0
"""
WORKER_CATALOG_READINESS_SQL = """
    WITH required_relations(name) AS (
        VALUES
            ('alembic_version'),
            ('leads'),
            ('lead_assignments'),
            ('users'),
            ('lead_messages'),
            ('whatsapp_processed_messages'),
            ('whatsapp_consent_campaigns'),
            ('whatsapp_consent_staff_evidence'),
            ('whatsapp_consent_requests'),
            ('whatsapp_consent_events'),
            ('whatsapp_consent_global_opt_outs'),
            ('whatsapp_consent_customer_decisions'),
            ('whatsapp_customer_followup_sequences'),
            ('whatsapp_customer_followup_stages'),
            ('whatsapp_manual_send_attempts')
    ),
    required_select(name) AS (
        VALUES
            ('alembic_version'),
            ('leads'),
            ('lead_assignments'),
            ('users'),
            ('lead_messages'),
            ('whatsapp_processed_messages'),
            ('whatsapp_consent_campaigns'),
            ('whatsapp_consent_events'),
            ('whatsapp_consent_global_opt_outs'),
            ('whatsapp_customer_followup_sequences'),
            ('whatsapp_customer_followup_stages'),
            ('whatsapp_manual_send_attempts')
    ),
    required_update(name) AS (
        VALUES
            ('leads'),
            ('lead_assignments'),
            ('users'),
            ('whatsapp_customer_followup_sequences'),
            ('whatsapp_customer_followup_stages'),
            ('whatsapp_manual_send_attempts')
    ),
    consent_owned(name) AS (
        VALUES
            ('whatsapp_consent_campaigns'),
            ('whatsapp_consent_staff_evidence'),
            ('whatsapp_consent_requests'),
            ('whatsapp_consent_events'),
            ('whatsapp_consent_global_opt_outs'),
            ('whatsapp_consent_customer_decisions')
    )
    SELECT
        current_user AS current_role,
        (
            SELECT NOT role.rolsuper
               AND NOT role.rolcreatedb
               AND NOT role.rolcreaterole
               AND NOT role.rolbypassrls
               AND role.rolcanlogin
            FROM pg_roles AS role
            WHERE role.rolname = current_user
        ) AS worker_role_restricted,
        pg_has_role(current_user, 'consent_runtime', 'USAGE')
            AS consent_runtime_membership,
        (
            SELECT NOT role.rolsuper
               AND NOT role.rolcreatedb
               AND NOT role.rolcreaterole
               AND NOT role.rolcanlogin
            FROM pg_roles AS role
            WHERE role.rolname = 'consent_owner'
        ) AS consent_owner_restricted,
        (SELECT version_num FROM public.alembic_version LIMIT 1)
            AS alembic_revision,
        has_schema_privilege(current_user, 'public', 'USAGE')
            AS public_schema_usage,
        has_schema_privilege(current_user, 'public', 'CREATE')
            AS public_schema_create,
        (
            SELECT COALESCE(bool_and(
                to_regclass('public.' || name) IS NOT NULL
            ), false)
            FROM required_relations
        ) AS relations_exist,
        (
            SELECT COALESCE(bool_and(
                CASE
                    WHEN to_regclass('public.' || name) IS NULL THEN false
                    ELSE has_table_privilege(
                        current_user, to_regclass('public.' || name), 'SELECT'
                    )
                END
            ), false)
            FROM required_select
        ) AS required_selects,
        (
            SELECT COALESCE(bool_and(
                CASE
                    WHEN to_regclass('public.' || name) IS NULL THEN false
                    ELSE has_any_column_privilege(
                        current_user, to_regclass('public.' || name), 'UPDATE'
                    )
                END
            ), false)
            FROM required_update
        ) AS required_updates,
        has_table_privilege(
            current_user, 'public.lead_messages', 'INSERT'
        ) AS lead_message_insert,
        (
            SELECT COALESCE(bool_and(
                CASE
                    WHEN to_regclass('public.' || name) IS NULL THEN false
                    ELSE pg_get_userbyid(class.relowner) = 'consent_owner'
                END
            ), false)
            FROM consent_owned
            LEFT JOIN pg_class AS class
              ON class.oid = to_regclass('public.' || name)
        ) AS consent_ownership,
        (
            SELECT COALESCE(bool_and(
                acl.privilege_type IS NULL
            ), true)
            FROM required_relations AS required
            JOIN pg_class AS class
              ON class.oid = to_regclass('public.' || required.name)
            LEFT JOIN LATERAL aclexplode(
                COALESCE(class.relacl, acldefault('r', class.relowner))
            ) AS acl ON acl.grantee = 0
        ) AS no_public_table_privileges,
        (
            SELECT pg_get_userbyid(procedure.proowner) = 'consent_owner'
               AND procedure.proconfig @>
                    ARRAY['search_path=pg_catalog']
               AND NOT EXISTS (
                    SELECT 1
                    FROM aclexplode(
                        COALESCE(
                            procedure.proacl,
                            acldefault('f', procedure.proowner)
                        )
                    ) AS acl
                    WHERE acl.grantee = 0
                      AND acl.privilege_type = 'EXECUTE'
               )
            FROM pg_proc AS procedure
            WHERE procedure.oid = to_regprocedure(
                'public.is_whatsapp_opt_out_message(text,text)'
            )
        ) AS classifier_security,
        (
            SELECT pg_get_userbyid(namespace.nspowner) = 'consent_owner'
               AND NOT EXISTS (
                    SELECT 1
                    FROM aclexplode(
                        COALESCE(
                            namespace.nspacl,
                            acldefault('n', namespace.nspowner)
                        )
                    ) AS acl
                    WHERE acl.grantee = 0
                      AND acl.privilege_type = 'CREATE'
               )
            FROM pg_namespace AS namespace
            WHERE namespace.nspname = 'consent_crypto'
        ) AS consent_crypto_security,
        (
            SELECT pg_get_userbyid(extension.extowner) = 'consent_owner'
               AND namespace.nspname = 'consent_crypto'
            FROM pg_extension AS extension
            JOIN pg_namespace AS namespace
              ON namespace.oid = extension.extnamespace
            WHERE extension.extname = 'pgcrypto'
        ) AS pgcrypto_security,
        CASE
            WHEN to_regprocedure(
                'public.is_whatsapp_opt_out_message(text,text)'
            ) IS NULL THEN false
            ELSE has_function_privilege(
                current_user,
                to_regprocedure(
                    'public.is_whatsapp_opt_out_message(text,text)'
                ),
                'EXECUTE'
            )
        END AS classifier_execute
"""


class JsonLogFormatter(logging.Formatter):
    """Emit one JSON object per log event without serializing exception data."""

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }, ensure_ascii=True)


def emit_operational_alert(event: str, **details: int | str) -> bool:
    """Deliver allowlisted operational alerts without logging endpoints."""
    allowed_events = {
        "worker_process_exited",
        "worker_process_health_failed",
        "database_failures_repeated",
        "stale_claims_recovered",
        "meta_failures_repeated",
        "meta_outcomes_unresolved",
        "send_volume_threshold_exceeded",
    }
    if event not in allowed_events:
        raise ValueError("Unsupported WhatsApp worker alert event")

    url = os.getenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL", ""
    ).strip()
    parsed = urlparse(url)
    if (
        not url
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        logger.critical(
            "event=operational_alert_unrouted alert_event=%s",
            event,
        )
        return False

    safe_details = {
        key: value
        for key, value in details.items()
        if key in {
            "count",
            "threshold",
            "consecutive_failures",
            "revision",
        }
        and isinstance(value, (int, str))
    }
    try:
        response = requests.post(
            url,
            json={
                "source": "whatsapp_customer_followup_worker",
                "event": event,
                "occurred_at": datetime.now(timezone.utc).isoformat(),
                "details": safe_details,
            },
            timeout=OPERATIONAL_ALERT_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        logger.error(
            "event=operational_alert_delivery_failed alert_event=%s "
            "error_type=%s",
            event,
            type(error).__name__,
        )
        return False

    logger.info(
        "event=operational_alert_delivered alert_event=%s",
        event,
    )
    return True


def _customer_followup_permission_is_verified(
    connection: Any,
    lead_id: int,
    campaign_id: int | None,
) -> bool:
    """Apply the feature gate and fail closed on unverifiable consent."""
    if campaign_id is None:
        return False
    return check_customer_followup_permission(
        connection,
        lead_id,
        campaign_id,
    ).allowed


def _customer_has_opted_out(
    connection: Any,
    lead_id: int,
    campaign_id: int,
) -> bool:
    """Apply the shared classifier to legacy inbound history after the last grant."""
    return connection.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM public.lead_messages AS message
                WHERE message.message_lead_id = :lead_id
                  AND message.messages IS NOT NULL
                  AND message.messages NOT LIKE :outgoing_prefix
                  AND public.is_whatsapp_opt_out_message(
                      'text', message.messages
                  )
                  AND message.message_datetime AT TIME ZONE 'UTC' >
                      COALESCE(
                          (
                              SELECT max(event.event_at)
                              FROM public.whatsapp_consent_events AS event
                              WHERE event.lead_id = :lead_id
                                AND event.campaign_id = :campaign_id
                                AND event.event_type = 'granted'
                          ),
                          '-infinity'::timestamptz
                      )
            )
            """
        ),
        {
            "lead_id": lead_id,
            "campaign_id": campaign_id,
            "outgoing_prefix": f"{OUTGOING_MESSAGE_MARKER}%",
        },
    ).scalar_one()


def _due_lead_ids() -> list[int]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT DISTINCT sequence.lead_id
                FROM public.whatsapp_customer_followup_stages AS stage
                JOIN public.whatsapp_customer_followup_sequences AS sequence
                    ON sequence.sequence_id = stage.sequence_id
                WHERE stage.status = 'pending'
                  AND stage.due_at <= CURRENT_TIMESTAMP
                  AND sequence.status = 'active'
                  AND (
                        stage.stage = 1
                        OR EXISTS (
                            SELECT 1
                            FROM public.whatsapp_customer_followup_stages
                                AS first_stage
                            WHERE first_stage.sequence_id = stage.sequence_id
                              AND first_stage.stage = 1
                              AND first_stage.status = 'sent'
                        )
                  )
                ORDER BY sequence.lead_id
                LIMIT :batch_size
                """
            ),
            {"batch_size": BATCH_SIZE},
        ).all()
    return [int(row[0]) for row in rows]


def _recover_stale_claims() -> int:
    """Mark expired in-flight sends unknown; never return them to pending."""
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                WITH stale_candidates AS MATERIALIZED (
                    SELECT DISTINCT sequence.sequence_id, sequence.lead_id
                    FROM public.whatsapp_customer_followup_sequences
                        AS sequence
                    JOIN public.whatsapp_customer_followup_stages AS stage
                      ON stage.sequence_id = sequence.sequence_id
                    WHERE sequence.status = 'active'
                      AND stage.status = 'processing'
                      AND (
                            stage.attempted_at IS NULL
                            OR stage.attempted_at <= CURRENT_TIMESTAMP
                                - make_interval(mins => :stale_minutes)
                      )
                ),
                locked_leads AS MATERIALIZED (
                    SELECT lead.lead_id
                    FROM public.leads AS lead
                    JOIN (
                        SELECT DISTINCT lead_id FROM stale_candidates
                    ) AS candidate ON candidate.lead_id = lead.lead_id
                    ORDER BY lead.lead_id
                    FOR UPDATE OF lead
                ),
                locked_sequences AS MATERIALIZED (
                    SELECT sequence.sequence_id, sequence.lead_id
                    FROM public.whatsapp_customer_followup_sequences
                        AS sequence
                    JOIN locked_leads AS lead
                      ON lead.lead_id = sequence.lead_id
                    JOIN stale_candidates AS candidate
                      ON candidate.sequence_id = sequence.sequence_id
                    WHERE sequence.status = 'active'
                    ORDER BY sequence.lead_id, sequence.sequence_id
                    FOR UPDATE OF sequence
                ),
                stale_stages AS (
                    UPDATE public.whatsapp_customer_followup_stages
                        AS stale_stage
                    SET status = 'unknown',
                        reason = 'stale_claim_outcome_unknown',
                        updated_at = CURRENT_TIMESTAMP
                    FROM locked_sequences AS sequence
                    WHERE stale_stage.sequence_id = sequence.sequence_id
                      AND stale_stage.status = 'processing'
                      AND (
                            stale_stage.attempted_at IS NULL
                            OR stale_stage.attempted_at <= CURRENT_TIMESTAMP
                                - make_interval(mins => :stale_minutes)
                      )
                    RETURNING stale_stage.stage_id, stale_stage.sequence_id
                ),
                completed_sequences AS (
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'active'
                      AND sequence_id IN (
                          SELECT sequence_id FROM stale_stages
                      )
                    RETURNING sequence_id
                ),
                cancelled_stages AS (
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'cancelled',
                        reason = 'stale_claim_outcome_unknown',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'pending'
                      AND sequence_id IN (
                          SELECT sequence_id FROM completed_sequences
                      )
                    RETURNING stage_id
                )
                SELECT count(*) FROM stale_stages
                """
            ),
            {"stale_minutes": STALE_CLAIM_MINUTES},
        )
        return int(result.scalar_one())


def _recover_stale_manual_send_attempts() -> int:
    """Mark abandoned manual sends unknown; never retry them automatically."""
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE public.whatsapp_manual_send_attempts
                SET status = 'unknown',
                    completed_at = COALESCE(
                        completed_at, clock_timestamp()
                    ),
                    outcome_reason = 'stale_manual_send_outcome_unknown'
                WHERE status = 'processing'
                  AND started_at <= clock_timestamp()
                      - make_interval(mins => :stale_minutes)
                RETURNING attempt_id
                """
            ),
            {"stale_minutes": STALE_CLAIM_MINUTES},
        )
        return len(result.fetchall())


def _claim_due_stage(lead_id: int) -> dict[str, Any] | None:
    with engine.begin() as connection:
        lead = connection.execute(
            text(
                """
                SELECT lead_id
                FROM public.leads
                WHERE lead_id = :lead_id
                FOR UPDATE
                """
            ),
            {"lead_id": lead_id},
        ).first()
        if lead is None:
            return None

        row = connection.execute(
            text(
                """
                SELECT
                    sequence.sequence_id,
                    sequence.lead_id,
                    sequence.sales_person_id,
                    sequence.campaign_id,
                    sequence.started_at,
                    stage.stage_id,
                    stage.stage
                FROM public.whatsapp_customer_followup_sequences AS sequence
                JOIN public.whatsapp_customer_followup_stages AS stage
                    ON stage.sequence_id = sequence.sequence_id
                WHERE sequence.lead_id = :lead_id
                  AND sequence.status = 'active'
                  AND stage.status = 'pending'
                  AND stage.due_at <= CURRENT_TIMESTAMP
                  AND (
                        stage.stage = 1
                        OR EXISTS (
                            SELECT 1
                            FROM public.whatsapp_customer_followup_stages
                                AS first_stage
                            WHERE first_stage.sequence_id = stage.sequence_id
                              AND first_stage.stage = 1
                              AND first_stage.status = 'sent'
                        )
                  )
                ORDER BY stage.stage
                LIMIT 1
                FOR UPDATE OF sequence, stage SKIP LOCKED
                """
            ),
            {"lead_id": lead_id},
        ).mappings().first()
        if row is None:
            return None

        connection.execute(
            text(
                """
                UPDATE public.whatsapp_customer_followup_stages
                SET status = 'processing',
                    attempts = attempts + 1,
                    attempted_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE stage_id = :stage_id
                  AND status = 'pending'
                """
            ),
            {"stage_id": row["stage_id"]},
        )
        return dict(row)


def _record_skip(
    connection: Any,
    stage_id: int,
    sequence_id: int,
    reason: str,
    *,
    cancel_sequence: bool = False,
) -> None:
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = :status,
                reason = :reason,
                updated_at = CURRENT_TIMESTAMP
            WHERE stage_id = :stage_id
              AND status = 'processing'
            """
        ),
        {
            "status": "cancelled" if cancel_sequence else "skipped",
            "reason": reason,
            "stage_id": stage_id,
        },
    )
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = :status, updated_at = CURRENT_TIMESTAMP
            WHERE sequence_id = :sequence_id
              AND status = 'active'
            """
        ),
        {
            "status": "cancelled" if cancel_sequence else "completed",
            "sequence_id": sequence_id,
        },
    )
    connection.execute(
        text(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'cancelled',
                reason = :reason,
                updated_at = CURRENT_TIMESTAMP
            WHERE sequence_id = :sequence_id
              AND status = 'pending'
            """
        ),
        {"sequence_id": sequence_id, "reason": reason},
    )


def _prepare_claimed_stage(
    claim: dict[str, Any],
    settings: tuple[int, int, int, str, str] | None = None,
) -> dict[str, Any] | str:
    if settings is None:
        settings = whatsapp_customer_followup_settings()
    sequence_id = int(claim["sequence_id"])
    stage_id = int(claim["stage_id"])
    lead_id = int(claim["lead_id"])
    stage_number = int(claim["stage"])
    outcome = "not_sent"

    with engine.begin() as connection:
        lead = connection.execute(
            text(
                """
                SELECT lead_id, canonical_phone, name
                FROM public.leads
                WHERE lead_id = :lead_id
                FOR UPDATE
                """
            ),
            {"lead_id": lead_id},
        ).mappings().first()
        if lead is None:
            return outcome

        sequence = connection.execute(
            text(
                """
                SELECT sequence_id, lead_id, sales_person_id, started_at,
                       trigger_received_at, status,
                       campaign_id
                FROM public.whatsapp_customer_followup_sequences
                WHERE sequence_id = :sequence_id
                FOR UPDATE
                """
            ),
            {"sequence_id": sequence_id},
        ).mappings().first()
        stage = connection.execute(
            text(
                """
                SELECT stage_id, stage, status
                FROM public.whatsapp_customer_followup_stages
                WHERE stage_id = :stage_id
                  AND sequence_id = :sequence_id
                FOR UPDATE
                """
            ),
            {"stage_id": stage_id, "sequence_id": sequence_id},
        ).mappings().first()
        if (
            sequence is None
            or sequence["status"] != "active"
            or stage is None
            or stage["status"] != "processing"
        ):
            if (
                sequence is not None
                and sequence["status"] == "cancelled"
            ) or (
                stage is not None
                and stage["status"] == "cancelled"
            ):
                return "cancelled"
            return outcome

        assignment = connection.execute(
            text(
                """
                SELECT assignment.user_id, user_row.status AS user_status,
                       user_row.user_type_id, user_row.first_name
                FROM public.lead_assignments AS assignment
                JOIN public.users AS user_row
                    ON user_row.user_id = assignment.user_id
                WHERE assignment.lead_id = :lead_id
                  AND assignment.unassigned_at IS NULL
                ORDER BY assignment.assigned_at DESC, assignment.id DESC
                LIMIT 1
                FOR UPDATE OF assignment, user_row
                """
            ),
            {"lead_id": lead_id},
        ).mappings().first()
        if (
            assignment is None
            or assignment["user_id"] != sequence["sales_person_id"]
            or assignment["user_status"] != 1
            or assignment["user_type_id"] != 3
        ):
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "lead_assignment_ineligible",
                cancel_sequence=True,
            )
            return "skipped"

        if not _customer_followup_permission_is_verified(
            connection,
            lead_id,
            int(sequence["campaign_id"])
            if sequence["campaign_id"] is not None else None,
        ):
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "whatsapp_permission_unverified",
                cancel_sequence=True,
            )
            return "skipped"

        if _customer_has_opted_out(
            connection,
            lead_id,
            int(sequence["campaign_id"]),
        ):
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "customer_opted_out",
                cancel_sequence=True,
            )
            return "skipped"

        baseline = (
            sequence.get("trigger_received_at")
            or sequence["started_at"]
        )
        inbound_times = connection.execute(
            text(
                """
                SELECT
                    MAX(message.provider_event_at) AS latest_event_at,
                    COALESCE(
                        bool_or(
                            message.provider_event_at IS NULL
                            AND message.ingested_at >= :sequence_started_at
                        ),
                        false
                    ) AS unknown_event_since_sequence,
                    COALESCE(
                        bool_or(message.provider_event_at IS NULL),
                        false
                    ) AS has_unknown_event
                FROM public.whatsapp_processed_messages AS message
                WHERE message.lead_id = :lead_id
                  AND message.direction = 'inbound'
                  AND message.signature_verified IS TRUE
                """
            ),
            {
                "lead_id": lead_id,
                "sequence_started_at": sequence["started_at"],
            },
        ).mappings().first()
        if inbound_times["unknown_event_since_sequence"]:
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "unknown_inbound_event_time",
                cancel_sequence=True,
            )
            return "cancelled"
        latest_inbound = inbound_times["latest_event_at"]
        if latest_inbound is None:
            if inbound_times["has_unknown_event"]:
                _record_skip(
                    connection,
                    stage_id,
                    sequence_id,
                    "unknown_inbound_event_time",
                    cancel_sequence=True,
                )
                return "cancelled"
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "no_customer_message",
            )
            return "skipped"
        if latest_inbound >= baseline:
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "customer_replied",
                cancel_sequence=True,
            )
            return "cancelled"
        window_open = connection.execute(
            text(
                """
                SELECT :latest_inbound >
                    CURRENT_TIMESTAMP - INTERVAL '24 hours'
                """
            ),
            {"latest_inbound": latest_inbound},
        ).scalar_one()
        approved_template: WhatsAppApprovedTemplate | None = None
        if not window_open:
            try:
                approved_template = (
                    whatsapp_customer_followup_approved_template(
                        stage_number
                    )
                )
            except RuntimeError:
                logger.error(
                    "event=followup_template_configuration_invalid "
                    "stage_id=%s stage=%s",
                    stage_id,
                    stage_number,
                )
                _record_skip(
                    connection,
                    stage_id,
                    sequence_id,
                    "whatsapp_template_configuration_invalid",
                )
                return "skipped"
            if approved_template is None:
                logger.warning(
                    "event=followup_template_not_configured "
                    "stage_id=%s stage=%s",
                    stage_id,
                    stage_number,
                )
                _record_skip(
                    connection,
                    stage_id,
                    sequence_id,
                    "approved_whatsapp_template_not_configured",
                )
                return "skipped"

        canonical_phone = lead["canonical_phone"]
        if (
            canonical_phone is None
            or canonicalize_phone(canonical_phone) != canonical_phone
        ):
            _record_skip(
                connection,
                stage_id,
                sequence_id,
                "invalid_whatsapp_phone",
            )
            return "skipped"
        phone = canonical_phone[1:]

        _first_delay, second_delay, _poll_seconds, first_copy, second_copy = (
            settings
        )
        message = first_copy if stage_number == 1 else second_copy
        template_payload = None
        history_message = message
        if approved_template is not None:
            campaign_details = connection.execute(
                text(
                    """
                    SELECT business_display_name
                    FROM public.whatsapp_consent_campaigns
                    WHERE campaign_id = :campaign_id
                    """
                ),
                {"campaign_id": sequence["campaign_id"]},
            ).mappings().first()
            first_name = (
                lead["name"].strip().split()[0]
                if isinstance(lead["name"], str) and lead["name"].strip()
                else None
            )
            parameter_values = {
                "business_display_name": (
                    campaign_details["business_display_name"]
                    if campaign_details is not None else None
                ),
                "customer_first_name": first_name,
                "followup_message": message,
                "salesperson_first_name": assignment["first_name"],
            }
            template_components = []
            for component_type, sources in approved_template.components:
                parameters = []
                for source in sources:
                    value = parameter_values[source]
                    if not isinstance(value, str) or not value.strip():
                        logger.error(
                            "event=followup_template_parameter_missing "
                            "stage_id=%s source=%s",
                            stage_id,
                            source,
                        )
                        _record_skip(
                            connection,
                            stage_id,
                            sequence_id,
                            "whatsapp_template_parameter_source_missing",
                        )
                        return "skipped"
                    parameters.append({"type": "text", "text": value})
                template_components.append({
                    "type": component_type,
                    "parameters": parameters,
                })
            template_payload = {
                "name": approved_template.name,
                "language": {"code": approved_template.language},
            }
            if template_components:
                template_payload["components"] = template_components
            history_message = (
                "WhatsApp follow-up sent via approved template "
                f"{approved_template.name} ({approved_template.language})"
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET template_name = :template_name,
                        template_language = :template_language,
                        template_approval_reference =
                            :template_approval_reference,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'processing'
                    """
                ),
                {
                    "stage_id": stage_id,
                    "template_name": approved_template.name,
                    "template_language": approved_template.language,
                    "template_approval_reference":
                        approved_template.approval_reference,
                },
            )
        phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
        access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
        if not phone_number_id or not access_token:
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'failed',
                        reason = 'whatsapp_api_not_configured',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                    """
                ),
                {"stage_id": stage_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                    """
                ),
                {"sequence_id": sequence_id},
            )
            return "failed"

        prepared = {
            "sequence_id": sequence_id,
            "stage_id": stage_id,
            "lead_id": lead_id,
            "stage_number": stage_number,
            "sales_person_id": sequence["sales_person_id"],
            "phone": phone,
            "message": message,
            "history_message": history_message,
            "template_payload": template_payload,
            "second_delay_minutes": second_delay,
            "phone_number_id": phone_number_id,
            "access_token": access_token,
        }
        return prepared


def _record_send_outcome(
    prepared: dict[str, Any],
    outcome: str,
    *,
    provider_message_id: str | None = None,
    reason: str | None = None,
) -> None:
    sequence_id = prepared["sequence_id"]
    stage_id = prepared["stage_id"]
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
            {"lead_id": prepared["lead_id"]},
        )
        sequence = connection.execute(
            text(
                """
                SELECT status
                FROM public.whatsapp_customer_followup_sequences
                WHERE sequence_id = :sequence_id
                FOR UPDATE
                """
            ),
            {"sequence_id": sequence_id},
        ).mappings().first()
        stage = connection.execute(
            text(
                """
                SELECT status, provider_message_id, accepted_at
                FROM public.whatsapp_customer_followup_stages
                WHERE stage_id = :stage_id
                  AND sequence_id = :sequence_id
                FOR UPDATE
                """
            ),
            {"stage_id": stage_id, "sequence_id": sequence_id},
        ).mappings().first()
        if sequence is None or stage is None:
            if outcome == "sent":
                raise RuntimeError(
                    "Confirmed WhatsApp acceptance has no persistent stage"
                )
            return

        if outcome == "sent":
            if provider_message_id is None:
                raise ValueError(
                    "Confirmed WhatsApp acceptance requires a provider ID"
                )
            if stage["provider_message_id"] is not None:
                if (
                    stage["provider_message_id"] == provider_message_id
                    and stage["accepted_at"] is not None
                ):
                    return
                raise RuntimeError(
                    "Conflicting WhatsApp acceptance for follow-up stage"
                )

        if outcome != "sent":
            status_reason = reason or {
                "failed": "whatsapp_api_rejected",
                "unknown": "whatsapp_api_outcome_unknown",
            }[outcome]
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = :status,
                        reason = :reason,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'processing'
                    """
                ),
                {
                    "stage_id": stage_id,
                    "status": outcome,
                    "reason": status_reason,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND status = 'active'
                    """
                ),
                {"sequence_id": sequence_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'cancelled',
                        reason = :reason,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND status = 'pending'
                    """
                ),
                {"sequence_id": sequence_id, "reason": status_reason},
            )
            logger.warning(
                "event=followup_send_outcome stage_id=%s outcome=%s "
                "reason=%s",
                stage_id,
                outcome,
                status_reason,
            )
            if stage["status"] == "cancelled":
                connection.execute(
                    text(
                        """
                        UPDATE public.whatsapp_customer_followup_stages
                        SET reason = CONCAT_WS('; ', reason, :reason),
                            updated_at = CURRENT_TIMESTAMP
                        WHERE stage_id = :stage_id
                          AND status = 'cancelled'
                        """
                    ),
                    {"stage_id": stage_id, "reason": status_reason},
                )
            return

        accepted_at = datetime.now(timezone.utc)
        if sequence["status"] == "active" and stage["status"] == "processing":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'sent',
                        accepted_at = :accepted_at,
                        provider_message_id = :provider_message_id,
                        reason = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'processing'
                    """
                ),
                {
                    "stage_id": stage_id,
                    "accepted_at": accepted_at,
                    "provider_message_id": provider_message_id,
                },
            )
        elif stage["status"] == "unknown":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'sent',
                        accepted_at = :accepted_at,
                        provider_message_id = :provider_message_id,
                        reason = 'late_acceptance_reconciled',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'unknown'
                      AND provider_message_id IS NULL
                    """
                ),
                {
                    "stage_id": stage_id,
                    "accepted_at": accepted_at,
                    "provider_message_id": provider_message_id,
                },
            )
        elif stage["status"] == "cancelled":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET accepted_at = :accepted_at,
                        provider_message_id = :provider_message_id,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'cancelled'
                      AND provider_message_id IS NULL
                    """
                ),
                {
                    "stage_id": stage_id,
                    "accepted_at": accepted_at,
                    "provider_message_id": provider_message_id,
                },
            )
        elif sequence["status"] != "active" and stage["status"] == "processing":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'cancelled',
                        accepted_at = :accepted_at,
                        provider_message_id = :provider_message_id,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE stage_id = :stage_id
                      AND status = 'processing'
                      AND provider_message_id IS NULL
                    """
                ),
                {
                    "stage_id": stage_id,
                    "accepted_at": accepted_at,
                    "provider_message_id": provider_message_id,
                },
            )
        else:
            raise RuntimeError(
                "Confirmed WhatsApp acceptance cannot be reconciled "
                "from the current stage state"
            )

        if (
            sequence["status"] == "active"
            and stage["status"] == "processing"
            and prepared["stage_number"] == 1
        ):
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET due_at = :accepted_at
                            + make_interval(mins => :delay_minutes),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND stage = 2
                      AND status = 'pending'
                    """
                ),
                {
                    "accepted_at": accepted_at,
                    "delay_minutes": prepared["second_delay_minutes"],
                    "sequence_id": sequence_id,
                },
            )

        if stage["status"] == "unknown" and sequence["status"] == "active":
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND status = 'active'
                    """
                ),
                {"sequence_id": sequence_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_stages
                    SET status = 'cancelled',
                        reason = 'prior_stage_outcome_unknown',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND status = 'pending'
                    """
                ),
                {"sequence_id": sequence_id},
            )

        connection.execute(
            text(
                """
                INSERT INTO public.lead_messages
                    (messages, message_datetime, message_lead_id,
                     message_sales_person_id)
                VALUES
                    (:message, :message_datetime, :lead_id, :sales_person_id)
                """
            ),
            {
                "message": (
                    f"{OUTGOING_MESSAGE_MARKER}"
                    f"{prepared.get('history_message', prepared['message'])}"
                ),
                "message_datetime": accepted_at.replace(tzinfo=None),
                "lead_id": prepared["lead_id"],
                "sales_person_id": prepared["sales_person_id"],
            },
        )
        if sequence["status"] != "active" or stage["status"] != "processing":
            return

        if prepared["stage_number"] == 2:
            connection.execute(
                text(
                    """
                    UPDATE public.whatsapp_customer_followup_sequences
                    SET status = 'completed',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE sequence_id = :sequence_id
                      AND status = 'active'
                    """
                ),
                {"sequence_id": sequence_id},
            )


def _send_claimed_stage(
    claim: dict[str, Any],
    settings: tuple[int, int, int, str, str] | None = None,
) -> str:
    prepared = _prepare_claimed_stage(claim, settings)
    if isinstance(prepared, str):
        return prepared

    api_version = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
    try:
        response = requests.post(
            f"https://graph.facebook.com/{api_version}/"
            f"{prepared['phone_number_id']}/messages",
            headers={"Authorization": f"Bearer {prepared['access_token']}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": prepared["phone"],
                **(
                    {
                        "type": "template",
                        "template": prepared["template_payload"],
                    }
                    if prepared["template_payload"] is not None
                    else {
                        "type": "text",
                        "text": {
                            "preview_url": False,
                            "body": prepared["message"],
                        },
                    }
                ),
            },
            timeout=WHATSAPP_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        logger.warning(
            "WhatsApp follow-up outcome is unknown "
            "(stage_id=%s, error_type=%s)",
            prepared["stage_id"],
            type(error).__name__,
        )
        _record_send_outcome(
            prepared,
            "unknown",
            reason="whatsapp_api_outcome_unknown",
        )
        return "unknown"

    if not response.ok:
        if definite_provider_rejection(response):
            logger.error(
                "event=followup_meta_definite_failure stage_id=%s",
                prepared["stage_id"],
            )
            _record_send_outcome(prepared, "failed")
            return "failed"
        logger.warning(
            "event=followup_meta_uncertain_outcome stage_id=%s "
            "status_code=%s",
            prepared["stage_id"],
            getattr(response, "status_code", None),
        )
        _record_send_outcome(
            prepared,
            "unknown",
            reason="whatsapp_api_outcome_unknown",
        )
        return "unknown"

    provider_message_id = confirmed_provider_message_id(response)
    if provider_message_id is None:
        _record_send_outcome(
            prepared,
            "unknown",
            reason="whatsapp_acceptance_unconfirmed",
        )
        return "unknown"

    _record_send_outcome(
        prepared,
        "sent",
        provider_message_id=provider_message_id,
    )
    return "sent"


def run_whatsapp_customer_followups_job() -> dict[str, int]:
    """Process due customer follow-ups once without retrying uncertain sends."""
    settings = whatsapp_customer_followup_settings()
    summary = {
        "due_leads_checked": 0,
        "messages_sent": 0,
        "skipped_or_cancelled": 0,
        "failed_or_unknown": 0,
        "stale_claims_recovered": 0,
        "stale_manual_attempts_recovered": 0,
    }
    if not whatsapp_customer_followup_enabled():
        return summary
    write_worker_heartbeat()
    summary["stale_claims_recovered"] = _recover_stale_claims()
    summary["stale_manual_attempts_recovered"] = (
        _recover_stale_manual_send_attempts()
    )
    if summary["stale_claims_recovered"]:
        logger.critical(
            "event=followup_stale_claims_recovered count=%s",
            summary["stale_claims_recovered"],
        )
        emit_operational_alert(
            "stale_claims_recovered",
            count=summary["stale_claims_recovered"],
        )
    if summary["stale_manual_attempts_recovered"]:
        logger.critical(
            "event=manual_send_stale_claims_recovered count=%s",
            summary["stale_manual_attempts_recovered"],
        )
        emit_operational_alert(
            "stale_claims_recovered",
            count=summary["stale_manual_attempts_recovered"],
        )
    for lead_id in _due_lead_ids():
        write_worker_heartbeat()
        claim = _claim_due_stage(lead_id)
        if claim is None:
            continue
        summary["due_leads_checked"] += 1
        outcome = _send_claimed_stage(claim, settings)
        if outcome == "sent":
            summary["messages_sent"] += 1
        elif outcome in {"skipped", "cancelled"}:
            summary["skipped_or_cancelled"] += 1
        elif outcome in {"failed", "unknown"}:
            summary["failed_or_unknown"] += 1
    if summary["failed_or_unknown"]:
        logger.error(
            "event=followup_meta_failure_summary count=%s",
            summary["failed_or_unknown"],
        )
        emit_operational_alert(
            "meta_outcomes_unresolved",
            count=summary["failed_or_unknown"],
        )
    try:
        send_alert_threshold = int(os.getenv(
            "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_MAX_SENDS_PER_CYCLE", "25"
        ))
    except ValueError as error:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_MAX_SENDS_PER_CYCLE "
            "must be a positive integer"
        ) from error
    if send_alert_threshold < 1:
        raise RuntimeError(
            "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_MAX_SENDS_PER_CYCLE "
            "must be a positive integer"
        )
    if summary["messages_sent"] > send_alert_threshold:
        logger.critical(
            "event=followup_send_volume_threshold_exceeded "
            "messages_sent=%s threshold=%s",
            summary["messages_sent"],
            send_alert_threshold,
        )
        emit_operational_alert(
            "send_volume_threshold_exceeded",
            count=summary["messages_sent"],
            threshold=send_alert_threshold,
        )
    return summary


def _worker_heartbeat_path() -> Path | None:
    value = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE", "").strip()
    return Path(value) if value else None


def write_worker_heartbeat() -> None:
    """Atomically publish worker liveness without including customer data."""
    destination = _worker_heartbeat_path()
    if destination is None:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.tmp"
    )
    heartbeat = {
        "process_id": os.getpid(),
        "heartbeat_at": datetime.now(timezone.utc).isoformat(),
    }
    temporary.write_text(
        json.dumps(heartbeat, separators=(",", ":")),
        encoding="utf-8",
    )
    temporary.replace(destination)


def _worker_process_is_alive(process_id: int) -> bool:
    if process_id < 1:
        return False
    if os.name != "nt":
        try:
            os.kill(process_id, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    synchronize = 0x00100000
    wait_object_0 = 0
    wait_timeout = 0x00000102
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = (
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_ulong,
    )
    kernel32.WaitForSingleObject.restype = ctypes.c_ulong
    kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel32.OpenProcess(synchronize, False, process_id)
    if not handle:
        return False
    try:
        return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
    finally:
        kernel32.CloseHandle(handle)


def check_worker_process_health() -> bool:
    """Check heartbeat freshness and process liveness for an external watchdog."""
    heartbeat_path = _worker_heartbeat_path()
    if heartbeat_path is None:
        logger.error(
            "event=worker_process_health_failed "
            "reason=heartbeat_path_not_configured"
        )
        return False
    try:
        heartbeat = json.loads(heartbeat_path.read_text(encoding="utf-8"))
        process_id = heartbeat["process_id"]
        heartbeat_at = datetime.fromisoformat(heartbeat["heartbeat_at"])
        if (
            isinstance(process_id, bool)
            or not isinstance(process_id, int)
            or heartbeat_at.tzinfo is None
        ):
            raise ValueError("invalid heartbeat fields")
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        logger.error(
            "event=worker_process_health_failed reason=heartbeat_unavailable"
        )
        return False

    _first, _second, poll_seconds, _first_copy, _second_copy = (
        whatsapp_customer_followup_settings()
    )
    stale_after_seconds = max(
        PROCESS_HEARTBEAT_MINIMUM_STALE_SECONDS,
        poll_seconds * 3 + 30,
    )
    heartbeat_age = (
        datetime.now(timezone.utc) - heartbeat_at.astimezone(timezone.utc)
    ).total_seconds()
    if heartbeat_age > stale_after_seconds:
        logger.error(
            "event=worker_process_health_failed reason=stale_heartbeat "
            "heartbeat_age_seconds=%s",
            int(heartbeat_age),
        )
        return False
    if not _worker_process_is_alive(process_id):
        logger.error(
            "event=worker_process_health_failed reason=process_not_running"
        )
        return False
    logger.info(
        "event=worker_process_health_succeeded heartbeat_age_seconds=%s",
        int(max(heartbeat_age, 0)),
    )
    return True


def check_database_readiness() -> bool:
    """Verify worker role, schema revision, ownership, and SQL privileges."""
    expected_role = os.getenv("WHATSAPP_FOLLOWUP_DB_ROLE", "").strip()
    if not expected_role:
        logger.error(
            "event=database_readiness_failed "
            "reason=expected_worker_role_not_configured"
        )
        return False
    try:
        with engine.connect() as connection:
            connection.execute(text(WORKER_READINESS_SQL))
            result = connection.execute(
                text(WORKER_CATALOG_READINESS_SQL)
            ).mappings().one()
    except Exception as error:
        logger.error(
            "event=database_readiness_failed reason=catalog_check_error "
            "error_type=%s",
            type(error).__name__,
        )
        return False

    checks = {
        "worker_role": result["current_role"] == expected_role,
        "worker_role_restricted": result["worker_role_restricted"] is True,
        "consent_runtime_membership": (
            result["consent_runtime_membership"] is True
        ),
        "consent_owner_restricted": (
            result["consent_owner_restricted"] is True
        ),
        "migration_revision": (
            result["alembic_revision"] == EXPECTED_ALEMBIC_REVISION
        ),
        "public_schema_usage": result["public_schema_usage"] is True,
        "public_schema_no_create": result["public_schema_create"] is False,
        "required_relations": result["relations_exist"] is True,
        "required_select_privileges": result["required_selects"] is True,
        "required_update_privileges": result["required_updates"] is True,
        "message_history_insert": result["lead_message_insert"] is True,
        "consent_object_ownership": result["consent_ownership"] is True,
        "no_public_table_privileges": (
            result["no_public_table_privileges"] is True
        ),
        "classifier_security": result["classifier_security"] is True,
        "consent_crypto_security": (
            result["consent_crypto_security"] is True
        ),
        "pgcrypto_security": result["pgcrypto_security"] is True,
        "opt_out_classifier_execute": result["classifier_execute"] is True,
    }
    failed_checks = [
        name for name, passed in checks.items() if not passed
    ]
    if failed_checks:
        logger.error(
            "event=database_readiness_failed reason=preflight_checks_failed "
            "checks=%s",
            ",".join(failed_checks),
        )
        return False
    logger.info(
        "event=database_readiness_succeeded revision=%s role_verified=true",
        EXPECTED_ALEMBIC_REVISION,
    )
    return True


def configure_worker_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_path = os.getenv("WHATSAPP_CUSTOMER_FOLLOWUP_LOG_FILE", "").strip()
    if log_path:
        destination = Path(log_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                destination,
                maxBytes=5 * 1024 * 1024,
                backupCount=10,
                encoding="utf-8",
            )
        )
    formatter = JsonLogFormatter()
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=handlers)


def main() -> None:
    configure_worker_logging()
    parser = argparse.ArgumentParser()
    health_checks = parser.add_mutually_exclusive_group()
    health_checks.add_argument(
        "--health-check",
        action="store_true",
        help="check database readiness and exit without starting the worker",
    )
    health_checks.add_argument(
        "--process-health-check",
        action="store_true",
        help="check database readiness and fresh worker heartbeat, then exit",
    )
    arguments = parser.parse_args()
    _first, _second, poll_seconds, _first_copy, _second_copy = (
        whatsapp_customer_followup_settings()
    )
    if arguments.health_check:
        if not check_database_readiness():
            raise SystemExit(1)
        logger.info("WhatsApp customer follow-up database is ready")
        return
    if arguments.process_health_check:
        if not check_worker_process_health():
            emit_operational_alert("worker_process_health_failed")
            raise SystemExit(1)
        if not check_database_readiness():
            emit_operational_alert("database_failures_repeated")
            raise SystemExit(1)
        return

    consecutive_database_failures = 0
    consecutive_meta_failure_cycles = 0
    while True:
        try:
            write_worker_heartbeat()
            if not whatsapp_customer_followup_enabled():
                summary = run_whatsapp_customer_followups_job()
                logger.info(
                    "event=worker_disabled due_leads_checked=%s messages_sent=%s "
                    "skipped_or_cancelled=%s failed_or_unknown=%s",
                    summary["due_leads_checked"],
                    summary["messages_sent"],
                    summary["skipped_or_cancelled"],
                    summary["failed_or_unknown"],
                )
                time.sleep(poll_seconds)
                continue
            if not check_database_readiness():
                consecutive_database_failures += 1
                logger.error(
                    "event=database_readiness_failed "
                    "consecutive_database_failures=%s",
                    consecutive_database_failures,
                )
                if consecutive_database_failures >= 3:
                    logger.critical(
                        "event=repeated_database_failures "
                        "consecutive_database_failures=%s",
                        consecutive_database_failures,
                    )
                    emit_operational_alert(
                        "database_failures_repeated",
                        consecutive_failures=consecutive_database_failures,
                    )
                time.sleep(poll_seconds)
                continue
            summary = run_whatsapp_customer_followups_job()
            consecutive_database_failures = 0
            if summary["failed_or_unknown"]:
                consecutive_meta_failure_cycles += 1
                if consecutive_meta_failure_cycles >= 3:
                    logger.critical(
                        "event=repeated_meta_failures "
                        "consecutive_failure_cycles=%s",
                        consecutive_meta_failure_cycles,
                    )
                    emit_operational_alert(
                        "meta_failures_repeated",
                        consecutive_failures=(
                            consecutive_meta_failure_cycles
                        ),
                    )
            else:
                consecutive_meta_failure_cycles = 0
            logger.info(
                "event=worker_cycle_completed due_leads_checked=%s "
                "messages_sent=%s skipped_or_cancelled=%s "
                "failed_or_unknown=%s stale_claims_recovered=%s "
                "stale_manual_attempts_recovered=%s",
                summary["due_leads_checked"],
                summary["messages_sent"],
                summary["skipped_or_cancelled"],
                summary["failed_or_unknown"],
                summary["stale_claims_recovered"],
                summary["stale_manual_attempts_recovered"],
            )
        except Exception as error:
            consecutive_database_failures += 1
            logger.exception(
                "event=worker_cycle_failed "
                "consecutive_database_failures=%s error_type=%s; "
                "the next poll will resume from persistent state",
                consecutive_database_failures,
                type(error).__name__,
            )
            if consecutive_database_failures >= 3:
                logger.critical(
                    "event=repeated_worker_failures "
                    "consecutive_failures=%s",
                    consecutive_database_failures,
                )
                emit_operational_alert(
                    "database_failures_repeated",
                    consecutive_failures=consecutive_database_failures,
                )
        time.sleep(poll_seconds)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        try:
            emit_operational_alert("worker_process_exited")
        except Exception:
            logging.getLogger(__name__).exception(
                "event=worker_process_exit_alert_failed"
            )
        logging.getLogger(__name__).exception(
            "event=worker_process_exited_unexpectedly"
        )
        raise
