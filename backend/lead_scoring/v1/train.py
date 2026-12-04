"""Train and evaluate the synthetic-only lead-priority v1 pipelines."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.model_selection import (
    StratifiedKFold,
    cross_val_score,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from backend.lead_scoring.v1 import MODEL_VERSION
from backend.lead_scoring.v1.dataset import (
    ARTIFACT_DIR,
    CATEGORICAL_FEATURES,
    DATASET_COLUMNS,
    DATASET_PATH,
    FEATURE_COLUMNS,
    LABELS,
    NUMERIC_FEATURES,
    TARGET_COLUMN,
    generate_snapshots,
)


def _parse_feature(value: str, column: str) -> float | str | None:
    if value == "":
        return None
    if column in NUMERIC_FEATURES:
        return float(value)
    return value


def load_dataset(path: Path) -> tuple[np.ndarray, np.ndarray, list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != DATASET_COLUMNS:
            raise ValueError("Synthetic dataset columns do not match the v1 schema.")
        rows = list(reader)
    if len(rows) < 5_000:
        raise ValueError("The synthetic dataset must contain at least 5000 snapshots.")
    snapshot_ids = [row["snapshot_id"] for row in rows]
    lead_ids = [row["lead_association_id"] for row in rows]
    if len(set(snapshot_ids)) != len(rows) or len(set(lead_ids)) != len(rows):
        raise ValueError("Synthetic snapshot and lead identifiers must be unique.")
    labels = np.asarray([row[TARGET_COLUMN] for row in rows], dtype=object)
    if set(labels) != set(LABELS):
        raise ValueError("The synthetic dataset must contain COLD, WARM, and HOT labels.")
    features = np.asarray(
        [
            [_parse_feature(row[column], column) for column in FEATURE_COLUMNS]
            for row in rows
        ],
        dtype=object,
    )
    return features, labels, rows


def build_pipeline(estimator: Any) -> Pipeline:
    categorical_indices = [
        FEATURE_COLUMNS.index(column) for column in CATEGORICAL_FEATURES
    ]
    numeric_indices = [FEATURE_COLUMNS.index(column) for column in NUMERIC_FEATURES]
    categorical = Pipeline(
        steps=[
            (
                "imputer",
                SimpleImputer(
                    strategy="constant",
                    fill_value="__UNKNOWN__",
                    keep_empty_features=True,
                ),
            ),
            ("onehot", OneHotEncoder(handle_unknown="ignore")),
        ]
    )
    numeric = Pipeline(
        steps=[
            (
                "imputer",
                SimpleImputer(strategy="median", add_indicator=True),
            ),
            ("scale", StandardScaler()),
        ]
    )
    preprocessing = ColumnTransformer(
        transformers=[
            ("categorical", categorical, categorical_indices),
            ("numeric", numeric, numeric_indices),
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[
            ("preprocessing", preprocessing),
            ("classifier", estimator),
        ]
    )


def _model_candidates(seed: int) -> dict[str, Any]:
    return {
        "logistic_regression": LogisticRegression(
            max_iter=1_000,
            class_weight="balanced",
            random_state=seed,
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=180,
            min_samples_leaf=4,
            max_features="sqrt",
            class_weight="balanced_subsample",
            random_state=seed,
            n_jobs=-1,
        ),
    }


def _metrics(
    model: Pipeline,
    features: np.ndarray,
    labels: np.ndarray,
) -> dict[str, Any]:
    predictions = model.predict(features)
    report = classification_report(
        labels,
        predictions,
        labels=LABELS,
        output_dict=True,
        zero_division=0,
    )
    return {
        "test_accuracy": float(accuracy_score(labels, predictions)),
        "test_macro_f1": float(
            f1_score(labels, predictions, labels=LABELS, average="macro")
        ),
        "test_weighted_f1": float(
            f1_score(labels, predictions, labels=LABELS, average="weighted")
        ),
        "per_class": {
            label: {
                "precision": float(report[label]["precision"]),
                "recall": float(report[label]["recall"]),
                "f1": float(report[label]["f1-score"]),
                "support": int(report[label]["support"]),
            }
            for label in LABELS
        },
        "confusion_matrix_labels": list(LABELS),
        "confusion_matrix": confusion_matrix(
            labels, predictions, labels=LABELS
        ).tolist(),
    }


def train_and_evaluate(
    data_path: Path = DATASET_PATH,
    artifact_dir: Path = ARTIFACT_DIR,
    seed: int = 20261203,
) -> dict[str, Any]:
    if not data_path.exists():
        rows = generate_snapshots(seed=seed)
        data_path.parent.mkdir(parents=True, exist_ok=True)
        with data_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=DATASET_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    features, labels, rows = load_dataset(data_path)
    train_indices, test_indices = train_test_split(
        np.arange(len(labels)),
        test_size=0.2,
        random_state=seed,
        stratify=labels,
    )
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    reports: dict[str, Any] = {}
    for name, estimator in _model_candidates(seed).items():
        pipeline = build_pipeline(estimator)
        cv_scores = cross_val_score(
            pipeline,
            features[train_indices],
            labels[train_indices],
            cv=cv,
            scoring="f1_macro",
            n_jobs=1,
        )
        pipeline.fit(features[train_indices], labels[train_indices])
        report = _metrics(
            pipeline,
            features[test_indices],
            labels[test_indices],
        )
        report["training_cv_macro_f1_mean"] = float(cv_scores.mean())
        report["training_cv_macro_f1_std"] = float(cv_scores.std())
        reports[name] = report
        joblib.dump(pipeline, artifact_dir / f"{name}_pipeline.joblib")

    selected_name = max(
        reports,
        key=lambda name: reports[name]["training_cv_macro_f1_mean"],
    )
    selected_pipeline = build_pipeline(_model_candidates(seed)[selected_name])
    selected_pipeline.fit(features, labels)
    joblib.dump(selected_pipeline, artifact_dir / "selected_pipeline.joblib")

    class_counts = {
        label: int(np.count_nonzero(labels == label)) for label in LABELS
    }
    report_document = {
        "model_version": MODEL_VERSION,
        "disclaimer": (
            "This is a provisional ML-based lead-priority/interest score. "
            "The records and HOT/WARM/COLD labels are fictional and generated "
            "from documented rules. Metrics measure agreement with those "
            "synthetic rules, not real-world purchase prediction accuracy or "
            "a probability of purchase."
        ),
        "dataset": {
            "path": str(data_path.name),
            "record_count": len(rows),
            "unique_fictional_lead_associations": len(
                {row["lead_association_id"] for row in rows}
            ),
            "feature_columns": list(FEATURE_COLUMNS),
            "post_score_outcome_columns_excluded_from_features": list(
                ("sale_status", "completion_date", "sale_amount", "product_sold",
                 "sale_lead_association_id", "completed_sale_within_90d")
            ),
            "target_column": TARGET_COLUMN,
            "class_counts": class_counts,
        },
        "evaluation": {
            "split": "80% stratified training / 20% holdout test",
            "random_seed": seed,
            "training_selection": "5-fold stratified cross-validation macro F1",
            "selected_by": "highest mean training-fold macro F1",
            "test_snapshot_count": int(len(test_indices)),
            "preprocessing": (
                "Imputation, unknown-category handling, one-hot encoding, and "
                "scaling are inside each pipeline and fitted only on its "
                "training partition. Numeric missingness indicators are kept."
            ),
            "target_leakage_prevention": (
                "Sales status, completion date, sale amount, product sold, "
                "sale association, snapshot ID, and lead association are not "
                "model features. Labels use only pre-score synthetic features."
            ),
            "selected_pipeline_refit": (
                "After model selection, the selected pipeline is refit on all "
                "synthetic snapshots for provisional application scoring."
            ),
        },
        "synthetic_label_rules": {
            "hot": "Noisy intent score >= 6.7",
            "warm": "Noisy intent score >= 3.4 and < 6.7",
            "cold": "Noisy intent score < 3.4",
            "noise": "Gaussian score noise plus a 3% adjacent-class flip",
            "outcomes_used_for_labels": False,
        },
        "models": reports,
        "selected_model": selected_name,
        "score_definition": (
            "Rounded expected priority points from class probabilities using "
            "COLD=15, WARM=55, HOT=90; this is not a purchase probability."
        ),
    }
    (artifact_dir / "evaluation_report.json").write_text(
        json.dumps(report_document, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return report_document


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATASET_PATH)
    parser.add_argument("--output-dir", type=Path, default=ARTIFACT_DIR)
    parser.add_argument("--seed", type=int, default=20261203)
    args = parser.parse_args()
    report = train_and_evaluate(args.data, args.output_dir, args.seed)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
