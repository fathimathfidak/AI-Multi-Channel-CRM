"""Generate isolated, reproducible synthetic lead snapshots."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


SNAPSHOT_COUNT = 5_000
DEFAULT_SEED = 20261203
FEATURE_COLUMNS = [
    "lead_source",
    "product_interest",
    "enquiry_type",
    "price_enquiry",
    "discount_enquiry",
    "test_drive_interest",
    "purchase_readiness",
    "customer_response_frequency",
    "follow_up_activity",
    "engagement_level",
    "days_since_last_interaction",
]
LABEL_COLUMN = "label"
SNAPSHOT_ID_COLUMN = "snapshot_id"
LABELS = ["Cold", "Warm", "Hot"]


def _label_score(row: pd.Series) -> float:
    """Apply the documented rule score, treating missing features as neutral."""
    readiness_points = {
        "researching": 0.0,
        "comparing": 1.5,
        "shortlisting": 3.0,
        "ready_to_buy": 4.5,
    }
    source_points = {
        "Referral": 1.4,
        "Walk-in": 1.4,
        "Website": 0.7,
        "Social Media": 0.7,
        "Phone": 0.6,
        "Marketplace": 0.4,
    }
    enquiry_points = {
        "Product Information": 0.3,
        "Price Quote": 1.2,
        "Discount Offer": 1.1,
        "Test Drive": 1.3,
        "Financing": 1.0,
        "Availability": 0.6,
    }
    engagement_points = {"low": 0.0, "medium": 0.8, "high": 1.6}

    score = readiness_points.get(row["purchase_readiness"], 0.0)
    score += source_points.get(row["lead_source"], 0.0)
    score += 0.5 if pd.notna(row["product_interest"]) else 0.0
    score += enquiry_points.get(row["enquiry_type"], 0.0)
    for column, points in (
        ("price_enquiry", 0.65),
        ("discount_enquiry", 0.65),
        ("test_drive_interest", 0.9),
    ):
        if pd.notna(row[column]) and bool(row[column]):
            score += points
    response_count = row["customer_response_frequency"]
    followup_count = row["follow_up_activity"]
    if pd.notna(response_count):
        score += min(float(response_count) * 0.2, 2.4)
    if pd.notna(followup_count):
        score += min(float(followup_count) * 0.2, 1.6)
    score += engagement_points.get(row["engagement_level"], 0.0)

    days_since = row["days_since_last_interaction"]
    if pd.notna(days_since):
        if days_since <= 1:
            score += 1.5
        elif days_since <= 7:
            score += 1.0
        elif days_since <= 21:
            score += 0.4
    return score


def generate_snapshots(
    count: int = SNAPSHOT_COUNT, seed: int = DEFAULT_SEED
) -> pd.DataFrame:
    """Return synthetic snapshots with rule-based, deliberately noisy labels."""
    if count <= 0:
        raise ValueError("count must be a positive integer")

    rng = np.random.default_rng(seed)
    lead_source = rng.choice(
        ["Website", "Social Media", "Referral", "Walk-in", "Marketplace", "Phone"],
        count,
        p=[0.29, 0.20, 0.15, 0.12, 0.14, 0.10],
    )
    product_interest = rng.choice(
        ["SUV", "Sedan", "Hatchback", "Electric Vehicle", "Motorcycle"],
        count,
        p=[0.29, 0.25, 0.20, 0.15, 0.11],
    )
    enquiry_type = rng.choice(
        [
            "Product Information",
            "Price Quote",
            "Discount Offer",
            "Test Drive",
            "Financing",
            "Availability",
        ],
        count,
        p=[0.26, 0.23, 0.15, 0.16, 0.11, 0.09],
    )

    readiness = rng.choice(
        ["researching", "comparing", "shortlisting", "ready_to_buy"],
        count,
        p=[0.22, 0.30, 0.30, 0.18],
    )
    readiness_index = np.array(
        [{"researching": 0, "comparing": 1, "shortlisting": 2, "ready_to_buy": 3}[value]
         for value in readiness]
    )
    response_rate = np.array([0.9, 1.7, 3.3, 5.2])[readiness_index]
    responses = np.clip(rng.poisson(response_rate), 0, 12)
    followups = np.clip(
        rng.poisson(0.7 + responses * 0.32 + readiness_index * 0.3), 0, 10
    )

    recency_scale = np.array([25.0, 17.0, 9.0, 5.0])[readiness_index]
    raw_days_since = rng.exponential(recency_scale) + rng.uniform(0, 0.9, count)
    days_since = np.round(
        np.where(raw_days_since > 90, rng.uniform(75, 90, count), raw_days_since),
        4,
    )

    frame = pd.DataFrame(
        {
            "lead_source": lead_source,
            "product_interest": product_interest,
            "enquiry_type": enquiry_type,
            "price_enquiry": [
                bool(rng.random() < (0.78 if enquiry == "Price Quote" else 0.28))
                for enquiry in enquiry_type
            ],
            "discount_enquiry": [
                bool(rng.random() < (0.82 if enquiry == "Discount Offer" else 0.17))
                for enquiry in enquiry_type
            ],
            "test_drive_interest": [
                bool(rng.random() < (0.84 if enquiry == "Test Drive" else 0.18))
                for enquiry in enquiry_type
            ],
            "purchase_readiness": readiness,
            "customer_response_frequency": responses,
            "follow_up_activity": followups,
            "engagement_level": [
                rng.choice(
                    ["low", "medium", "high"],
                    p=(
                        [0.16, 0.44, 0.40]
                        if readiness_value >= 2
                        else [0.47, 0.40, 0.13]
                    ),
                )
                for readiness_value in readiness_index
            ],
            "days_since_last_interaction": days_since,
        }
    )

    missing_rates = {
        "lead_source": 0.025,
        "product_interest": 0.04,
        "enquiry_type": 0.025,
        "price_enquiry": 0.035,
        "discount_enquiry": 0.035,
        "test_drive_interest": 0.035,
        "purchase_readiness": 0.05,
        "customer_response_frequency": 0.035,
        "follow_up_activity": 0.04,
        "engagement_level": 0.05,
        "days_since_last_interaction": 0.03,
    }
    for column in (
        "price_enquiry",
        "discount_enquiry",
        "test_drive_interest",
    ):
        frame[column] = frame[column].astype(object)
    for column, rate in missing_rates.items():
        frame.loc[rng.random(count) < rate, column] = np.nan

    rule_scores = frame.apply(_label_score, axis=1).to_numpy()
    noisy_scores = rule_scores + rng.normal(0.0, 1.15, count)
    label_indices = np.where(noisy_scores >= 10.0, 2, np.where(noisy_scores >= 6.0, 1, 0))

    # A small adjacent-class flip adds realistic ambiguity without label leakage.
    for index in rng.choice(count, size=max(1, round(count * 0.035)), replace=False):
        if label_indices[index] == 0:
            label_indices[index] = 1
        elif label_indices[index] == 2:
            label_indices[index] = 1
        else:
            label_indices[index] = int(rng.choice([0, 2]))

    frame.insert(
        0,
        SNAPSHOT_ID_COLUMN,
        [f"SYN-{index:05d}" for index in range(1, count + 1)],
    )
    frame[LABEL_COLUMN] = np.asarray(LABELS, dtype=object)[label_indices]

    if frame[SNAPSHOT_ID_COLUMN].duplicated().any():
        raise RuntimeError("Synthetic snapshot IDs must be unique.")
    if frame.duplicated(subset=FEATURE_COLUMNS, keep=False).any():
        raise RuntimeError("Generation produced duplicate feature snapshots.")
    if not set(frame[LABEL_COLUMN].unique()).issubset(LABELS):
        raise RuntimeError("Generation produced an unsupported label.")
    return frame


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=SNAPSHOT_COUNT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).parent / "artifacts" / "synthetic_leads.csv",
    )
    args = parser.parse_args()

    snapshots = generate_snapshots(count=args.count, seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    snapshots.to_csv(args.output, index=False)
    print(f"Wrote {len(snapshots)} synthetic snapshots to {args.output}")


if __name__ == "__main__":
    main()
