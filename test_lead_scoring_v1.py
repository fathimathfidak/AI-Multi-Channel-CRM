from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.lead_scoring.v1.router import LeadScoringInput
from backend.lead_scoring.v1.dataset import (
    DATASET_COLUMNS,
    FEATURE_COLUMNS,
    IDENTIFIER_COLUMNS,
    LABELS,
    OUTCOME_COLUMNS,
    TARGET_COLUMN,
    _label_score,
    generate_snapshots,
)
from backend.lead_scoring.v1.service import build_feature_snapshot
from backend.main import app


class _Result:
    def __init__(self, *, row=None, scalar=None):
        self.row = row
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.row

    def one(self):
        return self.row

    def scalar_one(self):
        return self.scalar


class _FeatureConnection:
    def __init__(self):
        self.inbound_parameters = None

    def execute(self, statement, parameters):
        query = str(statement)
        if "FROM public.leads AS lead" in query:
            return _Result(
                row={
                    "created_at": datetime(2025, 12, 1, 0, 0),
                    "created_at_is_utc": True,
                    "source_channel": "WhatsApp",
                    "product_interest": None,
                    "enquiry_type": None,
                    "price_enquiry": None,
                    "discount_enquiry": None,
                    "test_drive_interest": None,
                }
            )
        if "FROM public.whatsapp_processed_messages" in query:
            self.inbound_parameters = parameters
            return _Result(scalar=True)
        return _Result(
            row={
                "total_manual": 0,
                "completed_manual": 0,
                "pending_manual": 0,
                "unclassified": 0,
                "last_followup_at": None,
                "next_followup_at": None,
            }
        )


def test_synthetic_dataset_has_unique_fictional_snapshots_and_excludes_outcomes():
    rows = generate_snapshots()

    assert len(rows) == 5_000
    assert len({row["snapshot_id"] for row in rows}) == 5_000
    assert len({row["lead_association_id"] for row in rows}) == 5_000
    assert {row[TARGET_COLUMN] for row in rows} == set(LABELS)
    assert set(OUTCOME_COLUMNS).isdisjoint(FEATURE_COLUMNS)
    assert set(IDENTIFIER_COLUMNS).isdisjoint(FEATURE_COLUMNS)
    assert set(FEATURE_COLUMNS).issubset(DATASET_COLUMNS)


def test_synthetic_label_score_does_not_depend_on_sale_outcome_fields():
    row = generate_snapshots(count=5_000)[0]
    original = _label_score(row)
    row.update(
        {
            "sale_status": "completed",
            "completion_date": "2099-01-01T00:00:00+00:00",
            "sale_amount": 999999,
            "product_sold": "fictional outcome",
            "sale_lead_association_id": "unrelated",
            "completed_sale_within_90d": True,
        }
    )

    assert _label_score(row) == original


def test_live_snapshot_preserves_unknown_message_coverage_and_bounds_events():
    connection = _FeatureConnection()
    scored_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

    features = build_feature_snapshot(connection, 42, scored_at)

    assert set(FEATURE_COLUMNS).issubset(features)
    assert features["verified_whatsapp_inbound_count_30d"] is None
    assert features["verified_whatsapp_inbound_recency_days_90d"] is None
    assert features["whatsapp_coverage_status"] == "unknown"
    assert connection.inbound_parameters["scored_at"] == scored_at
    assert connection.inbound_parameters["recency_start"] == datetime(
        2025, 10, 3, tzinfo=timezone.utc
    )


def test_scoring_input_accepts_controlled_values_and_rejects_extra_fields():
    assert LeadScoringInput(price_enquiry=True).price_enquiry is True
    with pytest.raises(ValidationError):
        LeadScoringInput(product_interest="untrusted free text")
    with pytest.raises(ValidationError):
        LeadScoringInput(customer_name="not a scoring input")


def test_scoring_input_endpoint_requires_authentication():
    response = TestClient(app).put(
        "/admin/leads/42/scoring-inputs",
        json={"price_enquiry": True},
    )

    assert response.status_code == 401
