"""Spec for the model-selection command (D13-D17, D19, D21): python -m ml.select.

Same small synthetic data set as tests/integration/test_train.py, through the real ETL
into the test database: 500 rows, every 20th a failure. Worked out by hand:
dev set 400 rows / 20 failures, final-test set 100 rows / 5 failures; out-of-fold
predictions cover every dev row exactly once, so every confusion matrix built on them
adds up to 400 rows with 20 failures.

The selection runs once for the module (it fits 6 candidates x 5 folds); tests that
change the saved files (--evaluate-test) work on their own copy of the output folder.
"""

import csv
import json
import shutil

import joblib
import pandas as pd
import pytest
import sklearn

from common.config import load_mysql_settings
from common.db import connect
from etl.load import load_file
from ml.features import FEATURE_NAMES
from ml.select import main as select_main
from ml.train import main as train_main
from test_train import FAILURE_READING, HEADER, N_ROWS, NORMAL_READING, synthetic_rows

pytestmark = pytest.mark.integration

DEV_ROWS, DEV_FAILURES = 400, 20
TEST_ROWS, TEST_FAILURES = 100, 5
MODEL_TYPES = {"logistic_regression", "random_forest", "hist_gradient_boosting"}
WEIGHTINGS = {"class_weight_balanced", "no_weighting"}


@pytest.fixture(scope="module")
def selected(tmp_path_factory):
    """Load the synthetic data, run python -m ml.train and python -m ml.select once."""
    base = tmp_path_factory.mktemp("select")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("MYSQL_DATABASE", load_mysql_settings(test=True).database)
        conn = connect(load_mysql_settings(test=True), autocommit=True)
        try:
            with conn.cursor() as cur:
                for table in ("etl_rejects", "sensor_readings", "etl_runs"):
                    cur.execute(f"DELETE FROM {table}")
        finally:
            conn.close()
        path = base / "synthetic.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
            writer.writerows(synthetic_rows())
        summary = load_file(path, lambda: connect(load_mysql_settings(test=True)), report_dir=base / "etl-reports")
        assert summary.rows_inserted == N_ROWS

        assert train_main(["--out-dir", str(base / "baseline")]) == 0
        (baseline_json,) = (base / "baseline").glob("*.json")
        assert select_main(["--out-dir", str(base / "models"), "--reports-dir", str(base / "reports")]) == 0
        yield {
            "base": base,
            "models": base / "models",
            "reports": base / "reports",
            "baseline": json.loads(baseline_json.read_text(encoding="utf-8")),
            "etl_run_id": summary.run_id,
        }


@pytest.fixture
def test_db(monkeypatch):
    """Point the command at the test database for this test (environment wins over .env)."""
    monkeypatch.setenv("MYSQL_DATABASE", load_mysql_settings(test=True).database)


@pytest.fixture
def models_copy(selected, tmp_path, test_db):
    """A private copy of the selection output, for tests that write to it."""
    target = tmp_path / "models"
    shutil.copytree(selected["models"], target)
    return target


def current(models_dir):
    pointer = json.loads((models_dir / "current.json").read_text(encoding="utf-8"))
    metadata = json.loads((models_dir / pointer["metadata_file"]).read_text(encoding="utf-8"))
    return pointer, metadata


def evaluate(models_dir):
    return select_main(["--out-dir", str(models_dir), "--evaluate-test"])


def assert_covers_the_dev_set(row):
    assert row["tp"] + row["fp"] + row["fn"] + row["tn"] == DEV_ROWS
    assert row["tp"] + row["fn"] == DEV_FAILURES


# --- the selection --------------------------------------------------------------------


def test_current_json_points_at_the_primary_pipeline_and_its_metadata(selected):
    pointer, metadata = current(selected["models"])

    assert pointer["model_version"] == metadata["model_version"]
    assert pointer["model_file"] == metadata["model_file"] == metadata["model_version"] + ".joblib"
    assert pointer["metadata_file"] == metadata["model_version"] + ".json"
    assert (selected["models"] / pointer["model_file"]).is_file()


def test_loaded_primary_model_goes_from_raw_readings_to_alarms_with_the_saved_threshold(selected):
    pointer, metadata = current(selected["models"])
    pipeline = joblib.load(selected["models"] / pointer["model_file"])

    proba = pipeline.predict_proba(pd.DataFrame([NORMAL_READING, FAILURE_READING]))[:, 1]
    alarms = (proba >= metadata["threshold"]).astype(int)

    assert 0 < metadata["threshold"] < 1
    assert list(alarms) == [0, 1]


def test_the_prediction_api_serves_what_ml_select_saved(selected):
    # The seam between ticket 06 and ticket 07: the API reads the real ml.select output
    # (file names and metadata keys), not only the hand-made folders of the unit tests.
    from fastapi.testclient import TestClient

    from api.main import create_app
    from common.config import ApiSettings

    _, metadata = current(selected["models"])
    client = TestClient(create_app(ApiSettings(model_dir=selected["models"], max_batch_size=10)))

    health = client.get("/health")
    body = client.post("/predict", json={"readings": [NORMAL_READING, FAILURE_READING]}).json()

    assert health.status_code == 200
    assert (health.json()["model_version"], health.json()["threshold"]) == (metadata["model_version"], metadata["threshold"])
    assert (body["model_version"], body["threshold"]) == (metadata["model_version"], metadata["threshold"])
    assert [p["failure_predicted"] for p in body["predictions"]] == [False, True]


def test_compares_three_models_with_and_without_class_weight_on_the_folds_of_ml_train(selected):
    _, metadata = current(selected["models"])
    comparison = metadata["cv"]["comparison"]
    baseline_folds = [f["validation_udis_sha256"] for f in selected["baseline"]["cv"]["results"]["no_weighting"]["folds"]]

    assert set(comparison) == MODEL_TYPES
    for model_type in MODEL_TYPES:
        assert set(comparison[model_type]) == WEIGHTINGS
        for result in comparison[model_type].values():
            assert [(f["fold"], f["rows"], f["failures"]) for f in result["folds"]] == [(i, 80, 4) for i in range(1, 6)]
            assert [f["validation_udis_sha256"] for f in result["folds"]] == baseline_folds  # same folds as ticket 05
            assert set(result["mean"]) >= {"pr_auc"} and set(result["std"]) >= {"pr_auc"}
    assert metadata["cv"]["validation_udis_sha256"] == baseline_folds
    assert (metadata["cv"]["n_splits"], metadata["cv"]["shuffle"], metadata["cv"]["random_state"]) == (5, True, 42)


def test_tree_models_use_fixed_random_state_and_the_primary_is_class_weighted(selected):
    _, metadata = current(selected["models"])
    params = metadata["cv"]["candidate_params"]

    assert params["random_forest"]["random_state"] == 42
    assert params["hist_gradient_boosting"]["random_state"] == 42
    assert metadata["model_type"] in MODEL_TYPES
    assert metadata["weighting"] == "class_weight_balanced"
    assert metadata["class_weight"] == "balanced"
    assert metadata["model_params"]["class_weight"] == "balanced"
    assert metadata["final_model"]["fitted_rows"] == DEV_ROWS  # refit on the dev set only, never the test rows


def test_thresholds_for_three_cost_ratios_come_from_out_of_fold_probabilities(selected):
    _, metadata = current(selected["models"])
    by_ratio = metadata["thresholds_by_cost_ratio"]

    assert metadata["cost_ratio"] == {"fn": 10, "fp": 1}
    assert set(by_ratio) == {"5:1", "10:1", "20:1"}
    assert metadata["threshold"] == by_ratio["10:1"]["threshold"]
    for row in by_ratio.values():
        assert_covers_the_dev_set(row)
        assert {"threshold", "recall", "precision", "cost", "expected_cost"} <= set(row)


def test_controls_are_scored_the_same_out_of_fold_way(selected):
    _, metadata = current(selected["models"])
    controls = metadata["controls"]

    assert set(controls) == {"precision_floor", "raw_features_only", "spc_3sigma"}
    assert controls["precision_floor"]["min_precision"] == 0.5
    assert controls["raw_features_only"]["features"] == [
        "air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min",
        "quality_type_L", "quality_type_M", "quality_type_H",
    ]
    assert controls["spc_3sigma"]["pr_auc"] is None  # alarm / no alarm only: no ranking to score
    for control in controls.values():
        assert_covers_the_dev_set(control)
        assert {"recall", "precision", "fn", "fp", "cost"} <= set(control)


def test_feature_distribution_baseline_covers_every_feature_and_the_probability(selected):
    _, metadata = current(selected["models"])
    dist = metadata["feature_distribution"]

    assert list(dist["features"]) == FEATURE_NAMES
    assert dist["rows"] == DEV_ROWS
    for column in [*dist["features"].values(), dist["failure_probability"]]:
        assert len(column["proportions"]) == len(column["cuts"]) + 1
        assert sum(column["proportions"]) == pytest.approx(1.0)


def test_metadata_records_versions_source_and_that_the_test_set_is_still_sealed(selected):
    _, metadata = current(selected["models"])

    assert metadata["sklearn_version"] == sklearn.__version__
    assert metadata["features"] == FEATURE_NAMES
    assert metadata["training_data"]["database"] == load_mysql_settings(test=True).database
    assert metadata["training_data"]["latest_success_etl_run_id"] == selected["etl_run_id"]
    assert (metadata["split"]["test_rows"], metadata["split"]["test_failures"]) == (TEST_ROWS, TEST_FAILURES)
    assert metadata["test_set_evaluated"] is False
    assert metadata["test_result"] is None


def test_writes_the_threshold_vs_cost_table_as_csv(selected):
    _, metadata = current(selected["models"])
    (path,) = selected["reports"].glob("threshold-cost-*.csv")

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [r["threshold"] for r in rows][:3] == ["0.01", "0.02", "0.03"]
    assert len(rows) == 99
    assert {"cost_5_1", "cost_10_1", "cost_20_1", "fn", "fp"} <= set(rows[0])
    assert metadata["model_version"] in path.name
    # The same table is in the metadata; its cheapest 10:1 row is the chosen threshold's cost.
    assert len(metadata["cost_curve"]) == 99
    assert min(r["cost_10_1"] for r in metadata["cost_curve"]) == metadata["thresholds_by_cost_ratio"]["10:1"]["cost"]


# --- the final-test set, once --------------------------------------------------------


def test_evaluate_test_scores_the_current_model_on_the_test_set_and_records_it(models_copy, capsys):
    assert evaluate(models_copy) == 0

    _, metadata = current(models_copy)
    result = metadata["test_result"]
    assert metadata["test_set_evaluated"] is True
    assert (result["rows"], result["failures"]) == (TEST_ROWS, TEST_FAILURES)
    assert result["tp"] + result["fp"] + result["fn"] + result["tn"] == TEST_ROWS
    assert result["tp"] + result["fn"] == TEST_FAILURES
    assert result["threshold"] == metadata["threshold"]
    assert 0 <= result["pr_auc"] <= 1
    assert result["evaluated_at"][:4].isdigit()
    assert "test set" in capsys.readouterr().out


def test_a_second_evaluation_is_refused_and_changes_nothing(models_copy, capsys):
    assert evaluate(models_copy) == 0
    _, first = current(models_copy)
    capsys.readouterr()

    assert evaluate(models_copy) == 3

    assert "already evaluated" in capsys.readouterr().err
    _, after = current(models_copy)
    assert after["test_result"] == first["test_result"]


def test_a_new_selection_cannot_evaluate_the_same_test_set_again(models_copy, capsys):
    assert evaluate(models_copy) == 0
    assert select_main(["--out-dir", str(models_copy), "--reports-dir", str(models_copy.parent / "reports")]) == 0
    capsys.readouterr()

    assert evaluate(models_copy) == 3

    assert "already evaluated" in capsys.readouterr().err


def test_evaluation_is_refused_when_the_data_changed_since_selection(models_copy, capsys):
    conn = connect(load_mysql_settings(test=True), autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE sensor_readings SET torque_nm = torque_nm + 1 WHERE udi = 1")
        try:
            assert evaluate(models_copy) == 1
        finally:
            with conn.cursor() as cur:
                cur.execute("UPDATE sensor_readings SET torque_nm = torque_nm - 1 WHERE udi = 1")
    finally:
        conn.close()

    assert "changed" in capsys.readouterr().err
    _, metadata = current(models_copy)
    assert metadata["test_set_evaluated"] is False


def test_evaluate_without_a_selected_model_is_a_clear_error(tmp_path, test_db, capsys):
    assert evaluate(tmp_path / "empty") == 1

    assert "python -m ml.select" in capsys.readouterr().err


def test_prints_the_comparison_threshold_and_control_tables(selected, test_db, capsys):
    assert select_main(["--out-dir", str(selected["base"] / "again"), "--reports-dir", str(selected["reports"])]) == 0
    out = capsys.readouterr().out

    assert "PR-AUC" in out and "random_forest" in out and "hist_gradient_boosting" in out
    assert "10:1" in out and "5:1" in out and "20:1" in out
    assert "SPC" in out and "N/A" in out and "precision >= 0.5" in out
    assert "sealed" in out


def test_the_drift_metrics_read_the_baseline_ml_select_saved(selected, mysql_test_conn):
    # The seam between ticket 06 and ticket 08: /metrics finds a baseline for every model
    # feature and for the probability in the real metadata (no "no_baseline" item).
    from fastapi.testclient import TestClient

    from api.main import create_app
    from common.config import ApiSettings

    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        cur.execute("DELETE FROM prediction_logs")
    settings = ApiSettings(model_dir=selected["models"], max_batch_size=10, drift_window=2, drift_min_samples=2,
                           prediction_log_db=load_mysql_settings(test=True))
    client = TestClient(create_app(settings))
    client.post("/predict", json={"readings": [NORMAL_READING, FAILURE_READING]})

    body = client.get("/metrics").json()

    assert [item["name"] for item in body["items"]] == [*FEATURE_NAMES, "failure_probability"]
    assert all(item["psi"] is not None and item["samples"] == 2 for item in body["items"])
