"""Live v1 feature extraction and append-only scoring snapshots."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sqlalchemy import text
from sqlalchemy.engine import Connection

from backend.database import engine
from backend.lead_scoring.v1 import MODEL_VERSION
from backend.lead_scoring.v1.dataset import FEATURE_COLUMNS, LABELS


logger = logging.getLogger(__name__)
MODEL_PATH = Path(__file__).parent / "artifacts" / "selected_pipeline.joblib"
SCORE_POINTS = np.asarray([15.0, 55.0, 90.0])


@lru_cache(maxsize=1)
def _load_model() -> Any:
    if not MODEL_PATH.is_file():
        raise RuntimeError(
            "The v1 lead-scoring model is missing; train the dedicated "
            "synthetic model before scoring leads."
        )
    return joblib.load(MODEL_PATH)


def _channel(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().casefold()
    if "whatsapp" in normalized:
        return "WhatsApp"
    if "facebook" in normalized or "meta" in normalized:
        return "Meta"
    if "instagram" in normalized:
        return "Instagram"
    if "website" in normalized or normalized in {"web", "online"}:
        return "Website"
    if "referral" in normalized:
        return "Referral"
    if "walk" in normalized:
        return "Walk-in"
    if "phone" in normalized or "call" in normalized:
        return "Phone"
    return None


def _as_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _lead_row(connection: Connection, lead_id: int) -> Any:
    return connection.execute(
        text(
            """
            SELECT lead.created_at,
                   COALESCE(source.name, NULLIF(BTRIM(lead.source), ''))
                       AS source_channel,
                   EXISTS (
                       SELECT 1
                       FROM public.crm_timestamp_metadata AS metadata
                       WHERE metadata.entity_name = 'public.leads'
                         AND metadata.record_id = lead.lead_id::TEXT
                         AND metadata.field_name = 'created_at'
                         AND metadata.convention = 'utc-v1'
                   ) AS created_at_is_utc,
                   input.product_interest,
                   input.enquiry_type,
                   input.price_enquiry,
                   input.discount_enquiry,
                   input.test_drive_interest
            FROM public.leads AS lead
            LEFT JOIN public.market_sources AS source
              ON source.market_source_id = lead.market_source_id
            LEFT JOIN public.lead_scoring_inputs AS input
              ON input.lead_id = lead.lead_id
            WHERE lead.lead_id = :lead_id
            """
        ),
        {"lead_id": lead_id},
    ).mappings().first()


def _manual_followup_features(
    connection: Connection,
    lead_id: int,
    scored_at: datetime,
) -> dict[str, Any]:
    row = connection.execute(
        text(
            """
            SELECT COUNT(*) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           LIKE '%"_manual_crm_followup": true%'
                   ) AS total_manual,
                   COUNT(*) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           LIKE '%"_manual_crm_followup": true%'
                         AND LOWER(COALESCE(status.name, '')) = 'completed'
                   ) AS completed_manual,
                   COUNT(*) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           LIKE '%"_manual_crm_followup": true%'
                         AND LOWER(COALESCE(status.name, ''))
                             NOT IN ('completed', 'cancelled')
                   ) AS pending_manual,
                   COUNT(*) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           NOT LIKE '%"_manual_crm_followup": true%'
                         AND COALESCE(followup.f_notes, '')
                           NOT LIKE '%"_manual_crm_followup": false%'
                   ) AS unclassified,
                   MAX(followup.f_created_at) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           LIKE '%"_manual_crm_followup": true%'
                         AND EXISTS (
                             SELECT 1
                             FROM public.crm_timestamp_metadata AS metadata
                             WHERE metadata.entity_name = 'public.follow_ups'
                               AND metadata.record_id =
                                   followup.follow_id::TEXT
                               AND metadata.field_name = 'f_created_at'
                               AND metadata.convention = 'utc-v1'
                         )
                   ) AS last_followup_at,
                   MIN(COALESCE(
                       followup.f_next_datetime,
                       followup.f_datetime
                   )) FILTER (
                       WHERE COALESCE(followup.f_notes, '')
                           LIKE '%"_manual_crm_followup": true%'
                         AND LOWER(COALESCE(status.name, ''))
                             NOT IN ('completed', 'cancelled')
                         AND (
                             (
                                 followup.f_next_datetime IS NOT NULL
                                 AND EXISTS (
                                     SELECT 1
                                     FROM public.crm_timestamp_metadata AS metadata
                                     WHERE metadata.entity_name =
                                           'public.follow_ups'
                                       AND metadata.record_id =
                                           followup.follow_id::TEXT
                                       AND metadata.field_name =
                                           'f_next_datetime'
                                       AND metadata.convention = 'utc-v1'
                                 )
                             )
                             OR (
                                 followup.f_next_datetime IS NULL
                                 AND EXISTS (
                                     SELECT 1
                                     FROM public.crm_timestamp_metadata AS metadata
                                     WHERE metadata.entity_name =
                                           'public.follow_ups'
                                       AND metadata.record_id =
                                           followup.follow_id::TEXT
                                       AND metadata.field_name = 'f_datetime'
                                       AND metadata.convention = 'utc-v1'
                                 )
                             )
                         )
                   ) AS next_followup_at
            FROM public.follow_ups AS followup
            LEFT JOIN public.follow_up_status AS status
              ON status.follow_up_status_id = followup.f_status
            WHERE followup.f_lead_id = :lead_id
            """
        ),
        {"lead_id": lead_id},
    ).mappings().one()

    if int(row["unclassified"] or 0) > 0:
        return {
            "total_followups": None,
            "completed_followups": None,
            "pending_followups": None,
            "last_followup_at": None,
            "next_followup_at": None,
            "days_since_last_followup": None,
            "days_until_next_followup": None,
        }

    last_followup = row["last_followup_at"]
    next_followup = row["next_followup_at"]
    if last_followup is not None and last_followup.tzinfo is None:
        last_followup = last_followup.replace(tzinfo=timezone.utc)
    if next_followup is not None and next_followup.tzinfo is None:
        next_followup = next_followup.replace(tzinfo=timezone.utc)

    return {
        "total_followups": int(row["total_manual"] or 0),
        "completed_followups": int(row["completed_manual"] or 0),
        "pending_followups": int(row["pending_manual"] or 0),
        "last_followup_at": _as_utc_iso(last_followup),
        "next_followup_at": _as_utc_iso(next_followup),
        "days_since_last_followup": (
            max(0.0, (scored_at - last_followup).total_seconds() / 86400)
            if last_followup is not None and last_followup <= scored_at
            else None
        ),
        "days_until_next_followup": (
            max(0.0, (next_followup - scored_at).total_seconds() / 86400)
            if next_followup is not None and next_followup >= scored_at
            else None
        ),
    }


def build_feature_snapshot(
    connection: Connection,
    lead_id: int,
    scored_at: datetime | None = None,
) -> dict[str, Any]:
    """Extract only non-PII, time-valid inputs and preserve unknowns as null."""
    snapshot_time = scored_at or datetime.now(timezone.utc)
    if snapshot_time.tzinfo is None:
        raise ValueError("scored_at must be timezone-aware")
    snapshot_time = snapshot_time.astimezone(timezone.utc)
    lead = _lead_row(connection, lead_id)
    if lead is None:
        raise ValueError("Cannot score a lead that does not exist")

    created_at = lead["created_at"]
    age_days: float | None = None
    if lead["created_at_is_utc"] and created_at is not None:
        created_at_utc = created_at.replace(tzinfo=timezone.utc)
        age_seconds = (snapshot_time - created_at_utc).total_seconds()
        if age_seconds >= 0:
            age_days = round(age_seconds / 86400, 4)

    has_verified_inbound = connection.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1
                FROM public.whatsapp_processed_messages
                WHERE lead_id = :lead_id
                  AND direction = 'inbound'
                  AND signature_verified IS TRUE
                  AND message_type = 'text'
                  AND provider_message_id IS NOT NULL
                  AND provider_event_at >= :recency_start
                  AND provider_event_at <= :scored_at
                  AND ingested_at <= :scored_at
            )
            """
        ),
        {
            "lead_id": lead_id,
            "recency_start": snapshot_time - timedelta(days=90),
            "scored_at": snapshot_time,
        },
    ).scalar_one()

    features: dict[str, Any] = {
        "lead_age_days": age_days,
        "source_channel_at_score": _channel(lead["source_channel"]),
        "product_interest": lead["product_interest"],
        "enquiry_type": lead["enquiry_type"],
        "price_enquiry": (
            str(lead["price_enquiry"]).lower()
            if lead["price_enquiry"] is not None
            else None
        ),
        "discount_enquiry": (
            str(lead["discount_enquiry"]).lower()
            if lead["discount_enquiry"] is not None
            else None
        ),
        "test_drive_interest": (
            str(lead["test_drive_interest"]).lower()
            if lead["test_drive_interest"] is not None
            else None
        ),
        "verified_whatsapp_inbound_count_30d": None,
        "verified_whatsapp_inbound_recency_days_90d": None,
        "response_frequency_30d": None,
        "response_time_hours": None,
        "interaction_channel": "WhatsApp" if has_verified_inbound else None,
        "whatsapp_coverage_status": "unknown",
        **_manual_followup_features(connection, lead_id, snapshot_time),
    }
    if not set(FEATURE_COLUMNS).issubset(features):
        raise RuntimeError("The live scoring features do not match the v1 model schema")
    return features


def _predict(features: dict[str, Any]) -> tuple[int, str]:
    missing = set(FEATURE_COLUMNS).difference(features)
    if missing:
        raise ValueError("A required v1 scoring feature is missing")
    model = _load_model()
    model_row = np.asarray(
        [[features[column] for column in FEATURE_COLUMNS]],
        dtype=object,
    )
    probabilities = model.predict_proba(model_row)[0]
    classes = list(model.classes_)
    ordered = np.asarray(
        [probabilities[classes.index(label)] for label in LABELS],
        dtype=float,
    )
    score = int(np.rint(float(ordered @ SCORE_POINTS)))
    classification = LABELS[int(np.argmax(ordered))]
    return max(0, min(100, score)), classification


def score_lead(
    connection: Connection,
    lead_id: int,
    scored_at: datetime | None = None,
) -> dict[str, Any]:
    timestamp = scored_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ValueError("scored_at must be timezone-aware")
    timestamp = timestamp.astimezone(timezone.utc)
    features = build_feature_snapshot(connection, lead_id, timestamp)
    score, classification = _predict(features)
    connection.execute(
        text(
            """
            INSERT INTO public.lead_scoring_snapshots
                (lead_id, scored_at, model_version, score, classification,
                 feature_snapshot)
            VALUES
                (:lead_id, :scored_at, :model_version, :score,
                 :classification, CAST(:feature_snapshot AS JSONB))
            """
        ),
        {
            "lead_id": lead_id,
            "scored_at": timestamp,
            "model_version": MODEL_VERSION,
            "score": score,
            "classification": classification,
            "feature_snapshot": json.dumps(features, allow_nan=False),
        },
    )
    return {
        "lead_id": lead_id,
        "score": score,
        "classification": classification,
        "model_version": MODEL_VERSION,
    }


def score_one_lead(lead_id: int) -> dict[str, Any]:
    with engine.begin() as connection:
        queued_at = connection.execute(
            text(
                """
                SELECT queued_at
                FROM public.lead_scoring_refresh_queue
                WHERE lead_id = :lead_id
                FOR UPDATE
                """
            ),
            {"lead_id": lead_id},
        ).scalar_one_or_none()
        result = score_lead(connection, lead_id)
        if queued_at is not None:
            connection.execute(
                text(
                    """
                    DELETE FROM public.lead_scoring_refresh_queue
                    WHERE lead_id = :lead_id AND queued_at = :queued_at
                    """
                ),
                {"lead_id": lead_id, "queued_at": queued_at},
            )
    return result


def refresh_lead_safely(lead_id: int) -> None:
    try:
        score_one_lead(lead_id)
    except Exception as error:
        log_refresh_failure(error, lead_id=lead_id)


def refresh_pending_scores(limit: int = 500) -> int:
    if limit <= 0:
        raise ValueError("limit must be positive")
    refreshed = 0
    with engine.begin() as connection:
        queued = connection.execute(
            text(
                """
                SELECT lead_id
                FROM public.lead_scoring_refresh_queue
                ORDER BY queued_at, lead_id
                LIMIT :limit
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"limit": limit},
        ).scalars().all()
        for lead_id in queued:
            score_lead(connection, int(lead_id))
            connection.execute(
                text(
                    "DELETE FROM public.lead_scoring_refresh_queue "
                    "WHERE lead_id = :lead_id"
                ),
                {"lead_id": lead_id},
            )
            refreshed += 1
    return refreshed


def refresh_pending_scores_safely(limit: int = 500) -> None:
    try:
        refresh_pending_scores(limit)
    except Exception as error:
        log_refresh_failure(error)


def refresh_all_scores() -> int:
    with engine.connect() as connection:
        lead_ids = connection.execute(
            text("SELECT lead_id FROM public.leads ORDER BY lead_id")
        ).scalars().all()
    for lead_id in lead_ids:
        score_one_lead(int(lead_id))
    return len(lead_ids)


def latest_score(connection: Connection, lead_id: int) -> dict[str, Any] | None:
    row = connection.execute(
        text(
            """
            SELECT score, classification
            FROM public.lead_scoring_snapshots
            WHERE lead_id = :lead_id
            ORDER BY scored_at DESC, snapshot_id DESC
            LIMIT 1
            """
        ),
        {"lead_id": lead_id},
    ).mappings().first()
    if row is None:
        return None
    return {
        "ai_lead_score": int(row["score"]),
        "ai_lead_classification": str(row["classification"]),
    }


def refresh_daily() -> tuple[int, int]:
    pending_count = refresh_pending_scores()
    all_count = refresh_all_scores()
    return pending_count, all_count


def log_refresh_failure(error: Exception, *, lead_id: int | None = None) -> None:
    logger.error(
        "Lead scoring refresh failed; the durable refresh queue remains available "
        "(lead_id=%s, error_type=%s)",
        lead_id,
        type(error).__name__,
        exc_info=error,
    )
