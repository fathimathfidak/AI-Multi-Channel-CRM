"""Generate fictional lead snapshots for the isolated v1 scoring experiment."""

from __future__ import annotations

import argparse
import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


SNAPSHOT_COUNT = 5_000
DEFAULT_SEED = 20261203
LABELS = ("COLD", "WARM", "HOT")

FEATURE_COLUMNS = (
    "lead_age_days",
    "source_channel_at_score",
    "product_interest",
    "enquiry_type",
    "price_enquiry",
    "discount_enquiry",
    "test_drive_interest",
    "verified_whatsapp_inbound_count_30d",
    "verified_whatsapp_inbound_recency_days_90d",
    "response_frequency_30d",
    "response_time_hours",
    "interaction_channel",
    "whatsapp_coverage_status",
    "total_followups",
    "completed_followups",
    "pending_followups",
    "days_since_last_followup",
    "days_until_next_followup",
)

NUMERIC_FEATURES = (
    "lead_age_days",
    "verified_whatsapp_inbound_count_30d",
    "verified_whatsapp_inbound_recency_days_90d",
    "response_frequency_30d",
    "response_time_hours",
    "total_followups",
    "completed_followups",
    "pending_followups",
    "days_since_last_followup",
    "days_until_next_followup",
)

CATEGORICAL_FEATURES = tuple(
    column for column in FEATURE_COLUMNS if column not in NUMERIC_FEATURES
)

IDENTIFIER_COLUMNS = ("snapshot_id", "lead_association_id")
TIMESTAMP_COLUMNS = (
    "scored_at",
    "lead_created_at",
    "last_inbound_at",
    "last_followup_at",
    "next_followup_at",
    "completion_date",
)
OUTCOME_COLUMNS = (
    "sale_status",
    "sale_amount",
    "product_sold",
    "sale_lead_association_id",
    "completed_sale_within_90d",
)
TARGET_COLUMN = "priority_label"
DATASET_COLUMNS = (
    *IDENTIFIER_COLUMNS,
    *TIMESTAMP_COLUMNS,
    *FEATURE_COLUMNS,
    *OUTCOME_COLUMNS,
    TARGET_COLUMN,
)

ARTIFACT_DIR = Path(__file__).parent / "artifacts"
DATASET_PATH = ARTIFACT_DIR / "synthetic_lead_snapshots.csv"
BASE_TIME = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)

SOURCES = ("WhatsApp", "Meta", "Instagram", "Website", "Referral", "Phone")
PRODUCTS = ("SUV", "Sedan", "Hatchback", "Electric Vehicle", "Motorcycle")
ENQUIRIES = (
    "product_information",
    "price_quote",
    "discount_offer",
    "test_drive",
    "financing",
    "availability",
)
INTERACTION_CHANNELS = ("WhatsApp", "Website", "Phone", "Email", "In person")


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""


def _label_score(row: dict[str, Any]) -> float:
    score = 0.0
    age = row["lead_age_days"]
    if age is not None:
        if age <= 3:
            score += 1.2
        elif age <= 14:
            score += 0.7
        elif age <= 45:
            score += 0.2

    score += {
        "Referral": 1.0,
        "WhatsApp": 0.6,
        "Meta": 0.6,
        "Instagram": 0.5,
        "Website": 0.5,
        "Phone": 0.4,
    }.get(row["source_channel_at_score"], 0.0)
    score += 0.45 if row["product_interest"] is not None else 0.0
    score += {
        "product_information": 0.2,
        "price_quote": 0.9,
        "discount_offer": 0.8,
        "test_drive": 1.1,
        "financing": 0.7,
        "availability": 0.5,
    }.get(row["enquiry_type"], 0.0)
    score += 0.55 if row["price_enquiry"] is True else 0.0
    score += 0.5 if row["discount_enquiry"] is True else 0.0
    score += 0.8 if row["test_drive_interest"] is True else 0.0

    inbound_count = row["verified_whatsapp_inbound_count_30d"]
    if inbound_count is not None:
        score += min(float(inbound_count) * 0.16, 2.4)
    recency = row["verified_whatsapp_inbound_recency_days_90d"]
    if recency is not None:
        if recency <= 1:
            score += 1.1
        elif recency <= 7:
            score += 0.75
        elif recency <= 30:
            score += 0.4
    response_frequency = row["response_frequency_30d"]
    if response_frequency is not None:
        score += min(float(response_frequency) * 0.12, 1.0)
    response_time = row["response_time_hours"]
    if response_time is not None:
        score += 0.5 if response_time <= 2 else 0.2 if response_time <= 12 else 0.0
    score += 0.25 if row["interaction_channel"] is not None else 0.0

    completed = row["completed_followups"]
    pending = row["pending_followups"]
    if completed is not None:
        score += min(float(completed) * 0.18, 0.9)
    if pending is not None:
        score += min(float(pending) * 0.06, 0.3)
    days_since_followup = row["days_since_last_followup"]
    if days_since_followup is not None:
        if days_since_followup <= 3:
            score += 0.4
        elif days_since_followup <= 14:
            score += 0.2
    return score


def _make_snapshot(
    index: int,
    rng: random.Random,
    scored_at: datetime,
) -> dict[str, Any]:
    lead_id = f"SYN-LEAD-{index:05d}"
    lead_age = rng.randint(0, 180) if rng.random() >= 0.06 else None
    lead_created_at = (
        scored_at - timedelta(days=lead_age, hours=rng.randrange(24))
        if lead_age is not None
        else None
    )

    source = rng.choices(
        SOURCES,
        weights=(0.24, 0.24, 0.15, 0.16, 0.12, 0.09),
        k=1,
    )[0]
    product = rng.choice(PRODUCTS) if rng.random() >= 0.05 else None
    enquiry = rng.choice(ENQUIRIES) if rng.random() >= 0.04 else None
    price = rng.choice((True, False)) if rng.random() >= 0.05 else None
    discount = rng.choice((True, False)) if rng.random() >= 0.05 else None
    test_drive = rng.choice((True, False)) if rng.random() >= 0.05 else None

    coverage = rng.choices(
        ("complete", "partial", "unknown"),
        weights=(0.58, 0.24, 0.18),
        k=1,
    )[0]
    if coverage == "complete":
        inbound_count: int | None = rng.choices(
            (0, 1, 2, 4, 7, 12),
            weights=(0.18, 0.22, 0.2, 0.18, 0.14, 0.08),
            k=1,
        )[0]
        if inbound_count:
            last_inbound_days = rng.randint(0, 30)
        else:
            last_inbound_days = (
                rng.randint(31, 90) if rng.random() < 0.35 else None
            )
        response_frequency: int | None = (
            min(12, max(0, inbound_count + rng.randint(-2, 2)))
            if inbound_count
            else 0
        )
        response_time: float | None = (
            round(rng.expovariate(1 / 12) + 0.1, 2)
            if inbound_count
            else None
        )
        interaction_channel = (
            rng.choice(INTERACTION_CHANNELS)
            if last_inbound_days is not None
            else None
        )
    else:
        inbound_count = None
        last_inbound_days = None
        response_frequency = None
        response_time = None
        interaction_channel = None

    followup_coverage = rng.choices(
        ("complete", "unknown"),
        weights=(0.86, 0.14),
        k=1,
    )[0]
    if followup_coverage == "complete":
        total_followups: int | None = rng.randint(0, 7)
        completed_followups: int | None = rng.randint(0, total_followups)
        pending_followups: int | None = total_followups - completed_followups
        last_followup_days = (
            rng.randint(0, 120) if total_followups else None
        )
        next_followup_days = (
            rng.randint(1, 21) if pending_followups > 0 else None
        )
    else:
        total_followups = None
        completed_followups = None
        pending_followups = None
        last_followup_days = None
        next_followup_days = None
    recency_90d = last_inbound_days if last_inbound_days is not None else None

    row: dict[str, Any] = {
        "snapshot_id": f"SYN-SNAPSHOT-{index:05d}",
        "lead_association_id": lead_id,
        "scored_at": _iso(scored_at),
        "lead_created_at": _iso(lead_created_at),
        "last_inbound_at": (
            _iso(scored_at - timedelta(days=last_inbound_days))
            if last_inbound_days is not None
            else ""
        ),
        "last_followup_at": (
            _iso(scored_at - timedelta(days=last_followup_days))
            if last_followup_days is not None
            else ""
        ),
        "next_followup_at": (
            _iso(scored_at + timedelta(days=next_followup_days))
            if next_followup_days is not None
            else ""
        ),
        "lead_age_days": lead_age,
        "source_channel_at_score": source,
        "product_interest": product,
        "enquiry_type": enquiry,
        "price_enquiry": price,
        "discount_enquiry": discount,
        "test_drive_interest": test_drive,
        "verified_whatsapp_inbound_count_30d": inbound_count,
        "verified_whatsapp_inbound_recency_days_90d": recency_90d,
        "response_frequency_30d": response_frequency,
        "response_time_hours": response_time,
        "interaction_channel": interaction_channel,
        "whatsapp_coverage_status": coverage,
        "total_followups": total_followups,
        "completed_followups": completed_followups,
        "pending_followups": pending_followups,
        "days_since_last_followup": last_followup_days,
        "days_until_next_followup": next_followup_days,
    }

    sale_status = rng.choices(
        ("no_sale", "confirmed", "completed", "cancelled"),
        weights=(0.55, 0.18, 0.2, 0.07),
        k=1,
    )[0]
    completion_date = ""
    sale_amount: float | str = ""
    product_sold: str = ""
    sale_lead_association_id: str = ""
    if sale_status != "no_sale":
        sale_lead_association_id = lead_id
        product_sold = product or rng.choice(PRODUCTS)
        sale_amount = round(rng.uniform(900, 12_000), 2)
    completed_within_90d = sale_status == "completed"
    if completed_within_90d:
        completion_date = _iso(
            scored_at + timedelta(days=rng.randint(1, 90))
        )

    row.update(
        {
            "sale_status": sale_status,
            "completion_date": completion_date,
            "sale_amount": sale_amount,
            "product_sold": product_sold,
            "sale_lead_association_id": sale_lead_association_id,
            "completed_sale_within_90d": completed_within_90d,
        }
    )
    return row


def _label_score_with_noise(row: dict[str, Any], rng: random.Random) -> str:
    noisy_score = _label_score(row) + rng.gauss(0.0, 0.85)
    label = "HOT" if noisy_score >= 6.7 else "WARM" if noisy_score >= 3.4 else "COLD"
    if rng.random() < 0.03:
        if label == "HOT":
            label = "WARM"
        elif label == "COLD":
            label = "WARM"
        else:
            label = rng.choice(("COLD", "HOT"))
    return label


def generate_snapshots(
    count: int = SNAPSHOT_COUNT,
    seed: int = DEFAULT_SEED,
) -> list[dict[str, Any]]:
    if count < 5_000:
        raise ValueError("The synthetic scoring dataset must contain at least 5000 snapshots.")
    rng = random.Random(seed)
    rows = []
    for index in range(1, count + 1):
        scored_at = BASE_TIME - timedelta(
            days=rng.randint(0, 365),
            seconds=rng.randrange(86_400),
        )
        row = _make_snapshot(index, rng, scored_at)
        row[TARGET_COLUMN] = _label_score_with_noise(row, rng)
        rows.append(row)
    if len({row["snapshot_id"] for row in rows}) != count:
        raise RuntimeError("Synthetic snapshot identifiers are not unique.")
    if len({row["lead_association_id"] for row in rows}) != count:
        raise RuntimeError("Synthetic lead associations are not unique.")
    if {row[TARGET_COLUMN] for row in rows} != set(LABELS):
        raise RuntimeError("Synthetic generation must produce all three labels.")
    return rows


def write_dataset(path: Path = DATASET_PATH, seed: int = DEFAULT_SEED) -> int:
    rows = generate_snapshots(seed=seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=DATASET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=SNAPSHOT_COUNT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=DATASET_PATH)
    args = parser.parse_args()
    rows = generate_snapshots(count=args.count, seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=DATASET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} fictional snapshots to {args.output}")


if __name__ == "__main__":
    main()
