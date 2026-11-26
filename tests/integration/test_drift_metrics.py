"""Spec for GET /metrics (D21): PSI of the latest logged predictions against the training
baseline in the model metadata, per model feature and for the predicted probability.

The model is DummyClassifier(prior) behind the real feature step: every reading gets
3 / 10 = 0.3. Its metadata carries a hand-made baseline for three items, so each PSI below
is worked out by hand; the other nine features have no baseline on purpose.
"""

import socket
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from common.config import ApiSettings, load_mysql_settings
from ml.features import FEATURE_NAMES
from model_fixtures import NORMAL_READING, constant_model, write_model_dir

pytestmark = pytest.mark.integration

BASELINE = {
    "features": {
        "tool_wear_min": {"cuts": [100], "proportions": [0.5, 0.5]},
        "quality_type_H": {"cuts": [0], "proportions": [0.9, 0.1]},
    },
    "failure_probability": {"cuts": [0.25, 0.35], "proportions": [0.0, 1.0, 0.0]},
}
NEW_TOOL_M = {**NORMAL_READING, "quality_type": "M", "tool_wear_min": 0}
WORN_TOOL_H = {**NORMAL_READING, "quality_type": "H", "tool_wear_min": 200}
WORN_TOOL_M = {**NORMAL_READING, "quality_type": "M", "tool_wear_min": 200}
# Three new tools of type M and one worn tool of type H:
# tool_wear_min  bins (-inf, 100], (100, inf): [0.75, 0.25] vs [0.5, 0.5]
#   (0.75 - 0.5) * ln(0.75 / 0.5) = 0.25 * 0.405465  = 0.101366
#   (0.25 - 0.5) * ln(0.25 / 0.5) = -0.25 * -0.693147 = 0.173287   -> 0.274653 alert
# quality_type_H bins (-inf, 0], (0, inf): [0.75, 0.25] vs [0.9, 0.1]
#   (0.75 - 0.9) * ln(0.75 / 0.9) = -0.15 * -0.182322 = 0.027348
#   (0.25 - 0.1) * ln(0.25 / 0.1) = 0.15 * 0.916291   = 0.137444   -> 0.164792 watch
# failure_probability: all 0.3, in (0.25, 0.35]: [0, 1, 0], the baseline itself -> 0 stable
WINDOW = [NEW_TOOL_M, NEW_TOOL_M, NEW_TOOL_M, WORN_TOOL_H]


@pytest.fixture
def db(mysql_test_conn):
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        cur.execute("DELETE FROM prediction_logs")
    return mysql_test_conn


def make_settings(tmp_path, version="const-1", baseline=BASELINE, window=4, min_samples=4):
    folder = write_model_dir(tmp_path / version, constant_model(failures=3, rows=10), version=version,
                             threshold=0.5, feature_distribution=baseline)
    return ApiSettings(model_dir=folder, max_batch_size=1000, prediction_log_db=load_mysql_settings(test=True),
                       drift_window=window, drift_min_samples=min_samples)


def items_by_name(body):
    return {item["name"]: item for item in body["items"]}


def test_metrics_reports_psi_and_level_per_item_against_the_training_baseline(db, tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))
    client.post("/predict", json={"readings": WINDOW})

    response = client.get("/metrics")

    assert response.status_code == 200
    body = response.json()
    assert (body["model_version"], body["window_size"], body["min_samples"], body["samples"]) == ("const-1", 4, 4, 4)
    assert body["overall_level"] == "alert"
    items = items_by_name(body)
    assert list(items) == [*FEATURE_NAMES, "failure_probability"]
    assert items["tool_wear_min"]["psi"] == pytest.approx(0.274653, abs=1e-6)
    assert items["quality_type_H"]["psi"] == pytest.approx(0.164792, abs=1e-6)
    assert items["failure_probability"]["psi"] == pytest.approx(0.0, abs=1e-12)
    assert [items[n]["level"] for n in ("tool_wear_min", "quality_type_H", "failure_probability")] == [
        "alert", "watch", "stable"]
    assert {items[n]["kind"] for n in FEATURE_NAMES} == {"feature"}
    assert items["failure_probability"]["kind"] == "prediction"
    assert all(item["samples"] == 4 for item in body["items"])


def test_items_without_a_baseline_say_so(db, tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))
    client.post("/predict", json={"readings": WINDOW})

    items = items_by_name(client.get("/metrics").json())

    assert items["air_temp_k"] == {"name": "air_temp_k", "kind": "feature", "psi": None, "level": "no_baseline",
                                   "samples": 4}


def test_an_older_model_without_any_baseline_answers_no_baseline_not_an_error(db, tmp_path):
    client = TestClient(create_app(make_settings(tmp_path, baseline=None)))
    client.post("/predict", json={"readings": WINDOW})

    response = client.get("/metrics")

    assert response.status_code == 200
    assert {item["level"] for item in response.json()["items"]} == {"no_baseline"}
    assert response.json()["overall_level"] == "no_baseline"


def test_only_the_latest_window_of_predictions_counts(db, tmp_path):
    # Two worn tools first, then the window. With all six readings tool wear would be
    # [3/6, 3/6], exactly the baseline (PSI 0); only the latest four give 0.274653.
    client = TestClient(create_app(make_settings(tmp_path)))
    client.post("/predict", json={"readings": [WORN_TOOL_M, WORN_TOOL_M]})
    client.post("/predict", json={"readings": WINDOW})

    items = items_by_name(client.get("/metrics").json())

    assert items["tool_wear_min"]["psi"] == pytest.approx(0.274653, abs=1e-6)


def test_only_predictions_of_the_served_model_version_count(db, tmp_path):
    # Another model version logs four worn tools after ours; our window is unchanged.
    ours = TestClient(create_app(make_settings(tmp_path, version="const-1")))
    other = TestClient(create_app(make_settings(tmp_path, version="const-2")))
    ours.post("/predict", json={"readings": WINDOW})
    other.post("/predict", json={"readings": [WORN_TOOL_M] * 4})

    body = ours.get("/metrics").json()

    assert body["model_version"] == "const-1"
    assert items_by_name(body)["tool_wear_min"]["psi"] == pytest.approx(0.274653, abs=1e-6)


def test_fewer_predictions_than_the_minimum_report_insufficient_data(db, tmp_path):
    client = TestClient(create_app(make_settings(tmp_path, window=10, min_samples=5)))
    client.post("/predict", json={"readings": WINDOW})

    body = client.get("/metrics").json()

    assert (body["samples"], body["overall_level"]) == (4, "insufficient_data")
    assert items_by_name(body)["tool_wear_min"] == {
        "name": "tool_wear_min", "kind": "feature", "psi": None, "level": "insufficient_data", "samples": 4}


def test_the_thresholds_are_part_of_the_answer(db, tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))

    body = client.get("/metrics").json()

    assert body["thresholds"] == {"watch_from": 0.1, "alert_above": 0.25}


def test_a_database_that_cannot_be_reached_is_a_503_for_metrics_and_predict_still_works(db, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    settings = make_settings(tmp_path)
    client = TestClient(create_app(replace(settings, prediction_log_db=replace(settings.prediction_log_db, port=port))))

    metrics = client.get("/metrics")
    predict = client.post("/predict", json={"readings": WINDOW})

    assert metrics.status_code == 503
    assert metrics.json()["detail"].startswith("prediction log not available: cannot read prediction_logs")
    assert predict.status_code == 200
