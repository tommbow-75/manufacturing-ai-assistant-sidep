"""Spec for the training command (D13, D14, D17, D19): python -m ml.train.

A small synthetic data set goes through the real ETL into the test database, the
command trains on it, and the saved Pipeline must turn raw readings into probabilities.

The data is built so the expected numbers can be worked out by hand:
500 rows, every 20th udi a failure -> 25 failures (5%).
Split 80/20 stratified: dev 400 rows / 20 failures, test 100 rows / 5 failures.
5 stratified folds of the dev set: 80 rows / 4 failures each, so "always predict
normal" scores 76 / 80 = 0.95 accuracy in every fold.
"""

import csv
import json

import joblib
import pandas as pd
import pytest
import sklearn

from common.config import load_mysql_settings
from common.db import connect
from etl.load import load_file
from ml.train import main

pytestmark = pytest.mark.integration

HEADER = [
    "UDI", "Product ID", "Type", "Air temperature [K]", "Process temperature [K]",
    "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]",
    "Machine failure", "TWF", "HDF", "PWF", "OSF", "RNF",
]
N_ROWS = 500
FAILURE_EVERY = 20
NORMAL_READING = {
    "quality_type": "L", "air_temp_k": 298.5, "process_temp_k": 308.5,
    "rotational_speed_rpm": 1500, "torque_nm": 40.0, "tool_wear_min": 50,
}
# Looks like the synthetic failures: high torque on a worn tool (overstrain).
FAILURE_READING = {**NORMAL_READING, "rotational_speed_rpm": 1320, "torque_nm": 67.0, "tool_wear_min": 220}


def synthetic_rows():
    rows = []
    for udi in range(1, N_ROWS + 1):
        quality_type = "LMH"[udi % 3]
        air = 298.0 + (udi % 10) / 10
        failure = udi % FAILURE_EVERY == 0
        if failure:
            rpm, torque, wear = 1300 + udi % 40, 65.0 + udi % 5, 210 + udi % 20
        else:
            rpm, torque, wear = 1400 + udi * 11 % 300, 35.0 + udi * 7 % 15, udi * 13 % 150
        rows.append([
            udi, f"{quality_type}{10000 + udi}", quality_type, f"{air:.1f}", f"{air + 10:.1f}",
            rpm, f"{torque:.1f}", wear, int(failure), 0, 0, 0, int(failure), 0,
        ])
    return rows


@pytest.fixture
def train_db(mysql_test_conn, tmp_path, monkeypatch):
    """The test database emptied of loaded data; the command is pointed at it.

    load_mysql_settings() reads MYSQL_DATABASE; environment variables win over .env,
    so this aims the real command at the test database without touching production.
    """
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
    monkeypatch.setenv("MYSQL_DATABASE", load_mysql_settings(test=True).database)
    return mysql_test_conn


@pytest.fixture
def loaded(train_db, tmp_path):
    path = tmp_path / "synthetic.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(synthetic_rows())
    summary = load_file(path, lambda: connect(load_mysql_settings(test=True)), report_dir=tmp_path / "reports")
    assert summary.rows_inserted == N_ROWS
    return summary.run_id


def train(out_dir):
    assert main(["--out-dir", str(out_dir)]) == 0
    (model_path,) = out_dir.glob("*.joblib")
    (metadata_path,) = out_dir.glob("*.json")
    return model_path, json.loads(metadata_path.read_text(encoding="utf-8"))


def test_writes_one_pipeline_file_and_its_metadata_under_the_same_version(loaded, tmp_path):
    model_path, metadata = train(tmp_path / "models")

    assert metadata["model_version"].startswith("baseline-logreg-")
    assert model_path.name == metadata["model_version"] + ".joblib"
    assert metadata["model_file"] == model_path.name


def test_saved_pipeline_turns_raw_readings_into_failure_probabilities(loaded, tmp_path):
    model_path, _ = train(tmp_path / "models")
    pipeline = joblib.load(model_path)

    proba = pipeline.predict_proba(pd.DataFrame([NORMAL_READING, FAILURE_READING]))[:, 1]

    assert ((proba >= 0) & (proba <= 1)).all()
    assert proba[0] < 0.5 < proba[1]


def test_final_model_is_fitted_on_the_dev_set_only(loaded, tmp_path):
    model_path, metadata = train(tmp_path / "models")
    pipeline = joblib.load(model_path)

    assert pipeline.named_steps["scale"].n_samples_seen_ == 400  # not 500: the test rows never reached fit
    assert pipeline.named_steps["model"].class_weight == "balanced"
    assert metadata["final_model"]["class_weight"] == "balanced"
    assert metadata["final_model"]["fitted_rows"] == 400


def test_metadata_records_the_split_and_that_the_test_set_was_not_evaluated(loaded, tmp_path):
    _, metadata = train(tmp_path / "models")

    assert metadata["seed"] == 42
    assert metadata["test_set_evaluated"] is False
    split = metadata["split"]
    assert (split["dev_rows"], split["dev_failures"]) == (400, 20)
    assert (split["test_rows"], split["test_failures"]) == (100, 5)
    assert split["test_size"] == 0.2


def test_metadata_records_the_features_versions_source_and_d18_handling(loaded, tmp_path):
    _, metadata = train(tmp_path / "models")

    assert metadata["raw_input_columns"] == [
        "quality_type", "air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min",
    ]
    assert metadata["features"] == [
        "air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min",
        "temp_diff_k", "power_w", "strain_min_nm", "quality_type_L", "quality_type_M", "quality_type_H",
    ]
    assert metadata["sklearn_version"] == sklearn.__version__
    source = metadata["training_data"]
    assert source["database"] == load_mysql_settings(test=True).database
    assert (source["rows"], source["failures"]) == (500, 25)
    assert source["latest_success_etl_run_id"] == loaded
    assert len(source["data_sha256"]) == 64
    assert metadata["label_noise"]["decision"] == "D18-A"
    assert metadata["label_noise"]["failure_without_mode_rows"] == 0  # every synthetic failure has OSF = 1


def test_cross_validation_compares_class_weight_with_no_weighting_on_the_same_folds(loaded, tmp_path):
    _, metadata = train(tmp_path / "models")

    cv = metadata["cv"]
    assert (cv["n_splits"], cv["shuffle"], cv["random_state"], cv["threshold"]) == (5, True, 42, 0.5)
    groups = cv["results"]
    assert set(groups) == {"class_weight_balanced", "no_weighting"}
    for group in groups.values():
        assert [f["fold"] for f in group["folds"]] == [1, 2, 3, 4, 5]
        assert [(f["rows"], f["failures"]) for f in group["folds"]] == [(80, 4)] * 5
        assert [f["all_normal_accuracy"] for f in group["folds"]] == [0.95] * 5
        assert set(group["mean"]) >= {"pr_auc", "roc_auc", "recall", "precision", "accuracy", "all_normal_accuracy"}
        assert 0 <= group["mean"]["pr_auc"] <= 1
    # Same folds for both groups: identical validation rows in every fold.
    balanced, plain = groups["class_weight_balanced"]["folds"], groups["no_weighting"]["folds"]
    assert [f["validation_udis_sha256"] for f in balanced] == [f["validation_udis_sha256"] for f in plain]


def test_prints_cv_tables_and_the_file_paths(loaded, tmp_path, capsys):
    model_path, metadata = train(tmp_path / "models")
    out = capsys.readouterr().out

    assert "class_weight=balanced" in out and "no weighting" in out
    assert "PR-AUC" in out and "ROC-AUC" in out and "always normal" in out
    assert "test set: 100 rows (5 failures), sealed" in out
    assert str(model_path) in out
    assert str(model_path.with_suffix(".json")) in out


def test_no_training_data_is_a_clear_error(train_db, tmp_path, capsys):
    assert main(["--out-dir", str(tmp_path / "models")]) == 1

    assert "no rows in sensor_readings" in capsys.readouterr().err
    assert not (tmp_path / "models").exists() or not any((tmp_path / "models").iterdir())
