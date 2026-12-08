"""Train isolated baseline models and report synthetic-label performance."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.ensemble import RandomForestClassifier

from generate_data import (
    DEFAULT_SEED,
    FEATURE_COLUMNS,
    LABELS,
    LABEL_COLUMN,
    SNAPSHOT_COUNT,
    SNAPSHOT_ID_COLUMN,
    generate_snapshots,
)


CATEGORICAL_COLUMNS = [
    "lead_source",
    "product_interest",
    "enquiry_type",
    "price_enquiry",
    "discount_enquiry",
    "test_drive_interest",
    "purchase_readiness",
    "engagement_level",
]
NUMERIC_COLUMNS = [
    "customer_response_frequency",
    "follow_up_activity",
    "days_since_last_interaction",
]
ARTIFACT_DIR = Path(__file__).parent / "artifacts"


def build_pipeline(estimator: Any) -> Pipeline:
    """Create preprocessing and model pipeline; fitting occurs on split data only."""
    categorical = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore")),
        ]
    )
    numeric = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
            ("scale", StandardScaler()),
        ]
    )
    preprocessing = ColumnTransformer(
        transformers=[
            ("categorical", categorical, CATEGORICAL_COLUMNS),
            ("numeric", numeric, NUMERIC_COLUMNS),
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[("preprocessing", preprocessing), ("classifier", estimator)]
    )


def _model_candidates(seed: int) -> dict[str, Any]:
    return {
        "logistic_regression": LogisticRegression(
            max_iter=1_000, random_state=seed
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=200,
            min_samples_leaf=4,
            max_features="sqrt",
            random_state=seed,
            n_jobs=-1,
        ),
    }


def score_leads(model: Pipeline, features: pd.DataFrame) -> pd.DataFrame:
    """Return class predictions and expected-value buying-interest scores."""
    probabilities = model.predict_proba(features[FEATURE_COLUMNS])
    model_classes = list(model.classes_)
    ordered_probabilities = np.column_stack(
        [probabilities[:, model_classes.index(label)] for label in LABELS]
    )
    class_indices = ordered_probabilities.argmax(axis=1)
    score = ordered_probabilities @ np.array([15.0, 55.0, 90.0])

    return pd.DataFrame(
        {
            "predicted_class": np.asarray(LABELS, dtype=object)[class_indices],
            "buying_interest_score": np.round(score, 2),
            "probability_cold": ordered_probabilities[:, 0],
            "probability_warm": ordered_probabilities[:, 1],
            "probability_hot": ordered_probabilities[:, 2],
        },
        index=features.index,
    )


def _evaluate_model(
    model: Pipeline,
    features: pd.DataFrame,
    labels: pd.Series,
    snapshot_ids: pd.Series,
    model_name: str,
) -> tuple[dict[str, Any], pd.DataFrame]:
    predictions = model.predict(features)
    probabilities = model.predict_proba(features)
    model_classes = list(model.classes_)
    hot_probabilities = probabilities[:, model_classes.index("Hot")]
    is_hot = (labels == "Hot").astype(int)
    precision, recall, f1, support = precision_recall_fscore_support(
        labels, predictions, labels=LABELS, zero_division=0
    )

    calibration_frame = pd.DataFrame(
        {
            "bin": pd.cut(
                hot_probabilities,
                bins=np.linspace(0.0, 1.0, 11),
                include_lowest=True,
                duplicates="drop",
            ),
            "predicted_hot_probability": hot_probabilities,
            "observed_hot_rate": is_hot.to_numpy(),
        }
    )
    calibration_bins = (
        calibration_frame.groupby("bin", observed=True)
        .agg(
            sample_count=("observed_hot_rate", "size"),
            mean_predicted_probability=("predicted_hot_probability", "mean"),
            observed_hot_rate=("observed_hot_rate", "mean"),
        )
        .reset_index()
    )
    calibration_bins["bin"] = calibration_bins["bin"].astype(str)
    ece = float(
        np.average(
            np.abs(
                calibration_bins["mean_predicted_probability"]
                - calibration_bins["observed_hot_rate"]
            ),
            weights=calibration_bins["sample_count"],
        )
    )

    scores = score_leads(model, features)
    result = {
        "model": model_name,
        "test_accuracy": float(accuracy_score(labels, predictions)),
        "precision_macro": float(
            precision_recall_fscore_support(
                labels, predictions, labels=LABELS, average="macro", zero_division=0
            )[0]
        ),
        "recall_macro": float(
            precision_recall_fscore_support(
                labels, predictions, labels=LABELS, average="macro", zero_division=0
            )[1]
        ),
        "f1_macro": float(
            f1_score(labels, predictions, labels=LABELS, average="macro", zero_division=0)
        ),
        "precision_weighted": float(
            precision_recall_fscore_support(
                labels, predictions, labels=LABELS, average="weighted", zero_division=0
            )[0]
        ),
        "recall_weighted": float(
            precision_recall_fscore_support(
                labels, predictions, labels=LABELS, average="weighted", zero_division=0
            )[1]
        ),
        "f1_weighted": float(
            f1_score(
                labels, predictions, labels=LABELS, average="weighted", zero_division=0
            )
        ),
        "per_class": {
            label: {
                "precision": float(precision[index]),
                "recall": float(recall[index]),
                "f1": float(f1[index]),
                "support": int(support[index]),
            }
            for index, label in enumerate(LABELS)
        },
        "confusion_matrix_labels": LABELS,
        "confusion_matrix": confusion_matrix(
            labels, predictions, labels=LABELS
        ).tolist(),
        "hot_vs_rest": {
            "positive_class": "Hot",
            "pr_auc_average_precision": float(
                average_precision_score(is_hot, hot_probabilities)
            ),
            "roc_auc": float(roc_auc_score(is_hot, hot_probabilities)),
            "brier_score": float(brier_score_loss(is_hot, hot_probabilities)),
            "expected_calibration_error_10_bins": ece,
            "calibration_bins": calibration_bins.to_dict(orient="records"),
        },
        "score_range": [
            float(scores["buying_interest_score"].min()),
            float(scores["buying_interest_score"].max()),
        ],
        "classification_report": classification_report(
            labels,
            predictions,
            labels=LABELS,
            output_dict=True,
            zero_division=0,
        ),
    }

    prediction_frame = pd.DataFrame(
        {
            "snapshot_id": snapshot_ids.astype(str).to_numpy(),
            "actual_label": labels.to_numpy(),
            "predicted_label": predictions,
            "buying_interest_score": scores["buying_interest_score"].to_numpy(),
            "scored_class": scores["predicted_class"].to_numpy(),
            "probability_cold": scores["probability_cold"].to_numpy(),
            "probability_warm": scores["probability_warm"].to_numpy(),
            "probability_hot": scores["probability_hot"].to_numpy(),
        }
    )
    return result, prediction_frame


def train_and_evaluate(
    data_path: Path | None = None,
    artifact_dir: Path = ARTIFACT_DIR,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    data_path = data_path or artifact_dir / "synthetic_leads.csv"
    if not data_path.exists():
        generated = generate_snapshots(seed=seed)
        data_path.parent.mkdir(parents=True, exist_ok=True)
        generated.to_csv(data_path, index=False)

    dataset = pd.read_csv(data_path)
    required_columns = {SNAPSHOT_ID_COLUMN, *FEATURE_COLUMNS, LABEL_COLUMN}
    if set(dataset.columns) != required_columns:
        raise ValueError("Dataset columns do not match the synthetic prototype schema.")
    if len(dataset) != SNAPSHOT_COUNT:
        raise ValueError(f"Expected {SNAPSHOT_COUNT} snapshots, found {len(dataset)}.")
    if dataset[SNAPSHOT_ID_COLUMN].duplicated().any():
        raise ValueError("Dataset contains duplicate synthetic snapshot IDs.")
    if dataset.duplicated(subset=FEATURE_COLUMNS, keep=False).any():
        raise ValueError("Dataset contains duplicate feature snapshots.")
    if set(dataset[LABEL_COLUMN].dropna().unique()) != set(LABELS):
        raise ValueError("Dataset must contain all three target classes.")

    # IDs and targets are intentionally excluded; preprocessing is fitted within
    # each CV fold and then on the training partition, never on the test set.
    features = dataset[FEATURE_COLUMNS]
    labels = dataset[LABEL_COLUMN]
    train_indices, test_indices = train_test_split(
        dataset.index,
        test_size=0.25,
        random_state=seed,
        stratify=labels,
    )
    train_features = features.loc[train_indices]
    test_features = features.loc[test_indices]
    train_labels = labels.loc[train_indices]
    test_labels = labels.loc[test_indices]

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    reports: dict[str, Any] = {}
    prediction_frames: list[pd.DataFrame] = []
    artifact_dir.mkdir(parents=True, exist_ok=True)
    for model_name, estimator in _model_candidates(seed).items():
        pipeline = build_pipeline(estimator)
        cv_scores = cross_val_score(
            pipeline,
            train_features,
            train_labels,
            cv=cv,
            scoring="f1_macro",
            n_jobs=1,
        )
        pipeline.fit(train_features, train_labels)
        report, predictions = _evaluate_model(
            pipeline,
            test_features,
            test_labels,
            dataset.loc[test_indices, SNAPSHOT_ID_COLUMN],
            model_name,
        )
        report["cross_validation_macro_f1_mean"] = float(cv_scores.mean())
        report["cross_validation_macro_f1_std"] = float(cv_scores.std())
        reports[model_name] = report
        predictions.insert(0, "model", model_name)
        prediction_frames.append(predictions)
        joblib.dump(pipeline, artifact_dir / f"{model_name}.joblib")

    best_model_name = max(
        reports,
        key=lambda name: reports[name]["cross_validation_macro_f1_mean"],
    )
    report_document = {
        "disclaimer": (
            "All records and labels are synthetic. Metrics measure agreement with "
            "the prototype's synthetic label rules, not real-world purchase accuracy."
        ),
        "dataset": {
            "record_count": len(dataset),
            "feature_columns": FEATURE_COLUMNS,
            "target_column": LABEL_COLUMN,
            "class_counts": {
                label: int((labels == label).sum()) for label in LABELS
            },
            "missing_value_counts": {
                column: int(dataset[column].isna().sum()) for column in FEATURE_COLUMNS
            },
        },
        "evaluation": {
            "split": "75% train / 25% holdout test",
            "stratified": True,
            "random_seed": seed,
            "training_cv": "5-fold StratifiedKFold, macro F1",
            "selection_rule": "Highest mean training-CV macro F1",
            "test_record_count": len(test_indices),
            "target_leakage_prevention": (
                "snapshot_id and label are excluded from model features; all "
                "imputation, encoding, and scaling are fitted inside each pipeline."
            ),
        },
        "models": reports,
        "best_model_by_training_cv_macro_f1": best_model_name,
    }

    artifact_dir.mkdir(parents=True, exist_ok=True)
    (artifact_dir / "evaluation_report.json").write_text(
        json.dumps(report_document, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    pd.concat(prediction_frames, ignore_index=True).to_csv(
        artifact_dir / "test_predictions.csv", index=False
    )
    print(json.dumps(report_document, indent=2))
    return report_document


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=ARTIFACT_DIR / "synthetic_leads.csv",
    )
    parser.add_argument("--output-dir", type=Path, default=ARTIFACT_DIR)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    train_and_evaluate(args.data, args.output_dir, args.seed)


if __name__ == "__main__":
    main()
