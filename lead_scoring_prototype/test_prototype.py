"""Focused tests for the standalone synthetic lead-scoring prototype."""

import sys
from pathlib import Path

import pandas as pd
import pytest

PROTOTYPE_DIR = Path(__file__).parent
sys.path.insert(0, str(PROTOTYPE_DIR))

from generate_data import (  # noqa: E402
    FEATURE_COLUMNS,
    LABEL_COLUMN,
    SNAPSHOT_COUNT,
    SNAPSHOT_ID_COLUMN,
    generate_snapshots,
)
from train_evaluate import (  # noqa: E402
    _model_candidates,
    build_pipeline,
    score_leads,
    train_and_evaluate,
)


def test_generator_creates_exactly_5000_synthetic_nonduplicated_snapshots():
    dataset = generate_snapshots()

    assert len(dataset) == SNAPSHOT_COUNT == 5_000
    assert dataset[SNAPSHOT_ID_COLUMN].is_unique
    assert not dataset.duplicated(subset=FEATURE_COLUMNS).any()
    assert set(dataset[LABEL_COLUMN].unique()) == {"Cold", "Warm", "Hot"}
    assert all(value.startswith("SYN-") for value in dataset[SNAPSHOT_ID_COLUMN])
    assert not {
        "name",
        "email",
        "phone",
        "customer_id",
        "address",
    }.intersection(dataset.columns.str.lower())
    assert dataset[FEATURE_COLUMNS].isna().any().any()


def test_generator_is_reproducible_and_does_not_read_external_customer_data():
    first = generate_snapshots(seed=7)
    second = generate_snapshots(seed=7)
    pd.testing.assert_frame_equal(first, second)


def test_pipeline_uses_only_declared_features_and_supports_scoring():
    dataset = generate_snapshots()
    features = dataset[FEATURE_COLUMNS]
    labels = dataset[LABEL_COLUMN]
    pipeline = build_pipeline(_model_candidates(11)["logistic_regression"])

    pipeline.fit(features, labels)
    scores = score_leads(pipeline, features.iloc[:25])

    assert "label" not in FEATURE_COLUMNS
    assert SNAPSHOT_ID_COLUMN not in FEATURE_COLUMNS
    assert len(scores) == 25
    assert scores["buying_interest_score"].between(0, 100).all()
    assert set(scores["predicted_class"].unique()).issubset({"Cold", "Warm", "Hot"})


def test_training_reports_holdout_metrics_and_saves_isolated_artifacts(tmp_path):
    dataset = generate_snapshots()
    data_path = tmp_path / "synthetic_leads.csv"
    output_dir = tmp_path / "artifacts"
    dataset.to_csv(data_path, index=False)

    report = train_and_evaluate(data_path, output_dir, seed=13)

    assert report["dataset"]["record_count"] == 5_000
    assert report["evaluation"]["test_record_count"] == 1_250
    assert report["best_model_by_training_cv_macro_f1"] in {
        "logistic_regression",
        "random_forest",
    }
    assert set(report["models"]) == {"logistic_regression", "random_forest"}
    for model_report in report["models"].values():
        assert 0 <= model_report["precision_macro"] <= 1
        assert 0 <= model_report["recall_macro"] <= 1
        assert 0 <= model_report["f1_macro"] <= 1
        assert 0 <= model_report["hot_vs_rest"]["pr_auc_average_precision"] <= 1
        assert 0 <= model_report["hot_vs_rest"]["roc_auc"] <= 1
        assert 0 <= model_report["hot_vs_rest"]["brier_score"] <= 1
        assert len(model_report["confusion_matrix"]) == 3
        assert model_report["hot_vs_rest"]["calibration_bins"]
    assert "not real-world purchase accuracy" in report["disclaimer"]
    assert {
        "logistic_regression.joblib",
        "random_forest.joblib",
        "evaluation_report.json",
        "test_predictions.csv",
    }.issubset({path.name for path in output_dir.iterdir()})


def test_training_rejects_non_prototype_dataset_size(tmp_path):
    dataset = generate_snapshots().iloc[:10]
    data_path = tmp_path / "short.csv"
    dataset.to_csv(data_path, index=False)

    with pytest.raises(ValueError, match="Expected 5000 snapshots"):
        train_and_evaluate(data_path, tmp_path / "out")


def test_generation_rejects_invalid_record_count():
    with pytest.raises(ValueError, match="positive integer"):
        generate_snapshots(count=0)
