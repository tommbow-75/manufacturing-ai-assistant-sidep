"""Spec for the prediction API (D20): raw readings in, failure probability and decision out.

POST /predict  {"readings": [ {six raw readings}, ... ]}   1..PREDICT_MAX_BATCH readings
GET  /health

Models are the small ones in model_fixtures.py, trained here on synthetic data; no
database and no real data. Expected decisions come from the fixture's literal threshold
(0.37) and from hand-written readings that are clearly normal or clearly overstrained,
never from the API's own output.
"""

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from common.config import ApiSettings
from model_fixtures import NORMAL_READING, OVERSTRAIN_READING

THRESHOLD = 0.37  # what the model_dir fixture writes into the metadata


def client_for(model_dir, max_batch_size=1000):
    return TestClient(create_app(ApiSettings(model_dir=model_dir, max_batch_size=max_batch_size)))


@pytest.fixture
def client(model_dir):
    return client_for(model_dir)


def test_one_normal_reading_gets_its_probability_no_alarm_and_the_model_version(client):
    response = client.post("/predict", json={"readings": [NORMAL_READING]})

    assert response.status_code == 200
    body = response.json()
    assert (body["model_version"], body["threshold"]) == ("test-logreg-1", THRESHOLD)
    (prediction,) = body["predictions"]
    assert prediction["failure_probability"] < 0.05
    assert prediction["failure_predicted"] is False


def test_a_batch_keeps_request_order_and_flags_the_overstrained_reading(client):
    response = client.post("/predict", json={"readings": [NORMAL_READING, OVERSTRAIN_READING, NORMAL_READING]})

    assert response.status_code == 200
    predictions = response.json()["predictions"]
    assert [p["failure_predicted"] for p in predictions] == [False, True, False]
    assert predictions[1]["failure_probability"] > 0.95
    assert predictions[0]["failure_probability"] == predictions[2]["failure_probability"]


def test_every_decision_is_probability_at_or_above_the_metadata_threshold(client):
    # A sweep of torque x tool wear, from harmless to overstrained, so probabilities land on
    # both sides of 0.37. The rule is checked against the fixture's literal threshold.
    readings = [
        {**NORMAL_READING, "torque_nm": float(torque), "tool_wear_min": wear}
        for torque in range(30, 75, 5) for wear in range(0, 260, 20)
    ]
    predictions = client.post("/predict", json={"readings": readings}).json()["predictions"]

    assert len(predictions) == len(readings)
    assert {p["failure_predicted"] for p in predictions} == {True, False}
    for p in predictions:
        assert p["failure_predicted"] == (p["failure_probability"] >= THRESHOLD)


@pytest.mark.parametrize("threshold, expected", [(0.25, True), (0.3, True), (0.35, False)])
def test_the_decision_uses_the_threshold_from_the_metadata_not_0_5(tmp_path, threshold, expected):
    # The constant model gives every reading 3 / 10 = 0.3, its training failure rate.
    # At threshold 0.3 exactly, probability >= threshold raises the alarm.
    from model_fixtures import constant_model, write_model_dir

    folder = write_model_dir(tmp_path / "m", constant_model(failures=3, rows=10), version="const-1", threshold=threshold)
    body = client_for(folder).post("/predict", json={"readings": [NORMAL_READING, OVERSTRAIN_READING]}).json()

    assert body["threshold"] == threshold
    assert [p["failure_probability"] for p in body["predictions"]] == [0.3, 0.3]
    assert [p["failure_predicted"] for p in body["predictions"]] == [expected, expected]


def errors_of(response):
    assert response.status_code == 422, response.text
    return [(tuple(e["loc"]), e["type"]) for e in response.json()["detail"]]


def test_a_bad_value_is_a_422_naming_the_reading_index_and_the_field(client):
    bad = {**NORMAL_READING, "torque_nm": 999.0}  # a typo: limits are 0.0..200.0 Nm (docs/schema.md section 8)

    response = client.post("/predict", json={"readings": [NORMAL_READING, NORMAL_READING, bad]})

    assert errors_of(response) == [(("body", "readings", 2, "torque_nm"), "less_than_equal")]


def test_every_bad_field_of_every_reading_is_reported_at_once(client):
    readings = [
        {**NORMAL_READING, "quality_type": "X"},
        NORMAL_READING,
        {**NORMAL_READING, "air_temp_k": 25.0, "tool_wear_min": -1},  # deg C instead of K; negative wear
    ]

    assert errors_of(client.post("/predict", json={"readings": readings})) == [
        (("body", "readings", 0, "quality_type"), "literal_error"),
        (("body", "readings", 2, "air_temp_k"), "greater_than_equal"),
        (("body", "readings", 2, "tool_wear_min"), "greater_than_equal"),
    ]


def test_physical_limits_are_the_etl_limits_and_inclusive(client):
    edge = {  # every limit from docs/schema.md section 8, at its edge: accepted
        "quality_type": "H", "air_temp_k": 250.0, "process_temp_k": 400.0,
        "rotational_speed_rpm": 10000, "torque_nm": 0.0, "tool_wear_min": 1000,
    }
    assert client.post("/predict", json={"readings": [edge]}).status_code == 200

    outside = {**edge, "air_temp_k": 249.9, "process_temp_k": 400.1, "rotational_speed_rpm": 10001}
    assert errors_of(client.post("/predict", json={"readings": [outside]})) == [
        (("body", "readings", 0, "air_temp_k"), "greater_than_equal"),
        (("body", "readings", 0, "process_temp_k"), "less_than_equal"),
        (("body", "readings", 0, "rotational_speed_rpm"), "less_than_equal"),
    ]


def test_a_missing_field_is_named(client):
    reading = {k: v for k, v in NORMAL_READING.items() if k != "process_temp_k"}

    assert errors_of(client.post("/predict", json={"readings": [reading]})) == [
        (("body", "readings", 0, "process_temp_k"), "missing"),
    ]


def test_extra_fields_are_refused_not_silently_dropped(client):
    # A label (machine_failure) must never reach a prediction; a misspelt column must not vanish.
    reading = {**NORMAL_READING, "machine_failure": 1, "torque": 42.8}

    assert errors_of(client.post("/predict", json={"readings": [reading]})) == [
        (("body", "readings", 0, "machine_failure"), "extra_forbidden"),
        (("body", "readings", 0, "torque"), "extra_forbidden"),
    ]


@pytest.mark.parametrize("field, value, error", [
    ("torque_nm", "42.8", "float_type"),            # a string, not a number
    ("tool_wear_min", True, "int_type"),            # a boolean, not a number
    ("rotational_speed_rpm", 1551.5, "int_type"),   # integer column, like the ETL's integer rule
    ("quality_type", "m", "literal_error"),         # upper case only, like the ETL
])
def test_values_are_not_coerced(client, field, value, error):
    reading = {**NORMAL_READING, field: value}

    assert errors_of(client.post("/predict", json={"readings": [reading]})) == [(("body", "readings", 0, field), error)]


def test_integer_valued_numbers_are_fine_for_decimal_columns(client):
    reading = {**NORMAL_READING, "air_temp_k": 298, "torque_nm": 40}

    assert client.post("/predict", json={"readings": [reading]}).status_code == 200


def test_body_must_be_a_non_empty_readings_list(client):
    assert errors_of(client.post("/predict", json={"readings": []})) == [(("body", "readings"), "too_short")]
    assert errors_of(client.post("/predict", json=NORMAL_READING))[0] == (("body", "readings"), "missing")


def test_a_batch_at_the_limit_is_served_one_more_is_a_422_that_states_the_limit(model_dir):
    client = client_for(model_dir, max_batch_size=3)

    assert client.post("/predict", json={"readings": [NORMAL_READING] * 3}).status_code == 200
    response = client.post("/predict", json={"readings": [NORMAL_READING] * 4})
    assert errors_of(response) == [(("body", "readings"), "too_long")]
    error = response.json()["detail"][0]
    assert "at most 3 items" in error["msg"]
    assert "input" not in error  # the whole batch is not echoed back


def test_a_422_echoes_the_offending_value_and_the_limit(client):
    bad = {**NORMAL_READING, "torque_nm": 999.0}

    (error,) = client.post("/predict", json={"readings": [bad]}).json()["detail"]

    assert (error["input"], error["ctx"]) == (999.0, {"le": 200.0})


def test_the_batch_limit_is_in_the_published_schema(model_dir):
    schema = client_for(model_dir, max_batch_size=3).get("/openapi.json").json()

    assert schema["components"]["schemas"]["PredictRequest"]["properties"]["readings"]["maxItems"] == 3


def test_health_reports_the_loaded_model(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok", "model_loaded": True, "model_version": "test-logreg-1", "threshold": THRESHOLD, "reason": None,
    }


def test_without_a_model_the_service_starts_and_both_endpoints_answer_503_with_the_reason(tmp_path):
    with TestClient(create_app(ApiSettings(model_dir=tmp_path / "no-models", max_batch_size=1000))) as client:
        health = client.get("/health")
        predict = client.post("/predict", json={"readings": [NORMAL_READING]})

    assert health.status_code == 503
    body = health.json()
    assert (body["status"], body["model_loaded"], body["model_version"]) == ("unavailable", False, None)
    assert "current.json" in body["reason"] and "python -m ml.select" in body["reason"]
    assert predict.status_code == 503
    assert predict.json()["detail"].startswith("model not available:")
    assert "current.json" in predict.json()["detail"]


def test_a_broken_model_is_a_503_too_not_a_crash(tmp_path, trained_small_model):
    from model_fixtures import write_model_dir

    folder = write_model_dir(tmp_path / "m", trained_small_model, version="broken-1", threshold=0.37)
    (folder / "broken-1.joblib").write_bytes(b"not a pickle")

    with TestClient(create_app(ApiSettings(model_dir=folder, max_batch_size=1000))) as client:
        assert client.get("/health").status_code == 503
        response = client.post("/predict", json={"readings": [NORMAL_READING]})
    assert response.status_code == 503 and "broken-1.joblib" in response.json()["detail"]


def test_a_model_selected_after_start_up_is_served_without_a_restart(tmp_path, trained_small_model):
    from model_fixtures import write_model_dir

    folder = tmp_path / "models"
    with TestClient(create_app(ApiSettings(model_dir=folder, max_batch_size=1000))) as client:
        assert client.post("/predict", json={"readings": [NORMAL_READING]}).status_code == 503
        write_model_dir(folder, trained_small_model, version="later-1", threshold=0.37)
        response = client.post("/predict", json={"readings": [NORMAL_READING]})
        health = client.get("/health")

    assert response.status_code == 200 and response.json()["model_version"] == "later-1"
    assert health.json()["model_version"] == "later-1"


# --- /metrics without a database (ticket 08) ------------------------------------------


def test_without_a_database_metrics_is_a_503_that_says_why_and_predict_works(client):
    metrics = client.get("/metrics")

    assert metrics.status_code == 503
    assert metrics.json()["detail"].startswith("prediction log not available: no database configured")
    assert client.post("/predict", json={"readings": [NORMAL_READING]}).status_code == 200


def test_without_a_model_metrics_is_a_503_naming_the_model(tmp_path):
    from common.config import load_mysql_settings

    settings = ApiSettings(model_dir=tmp_path / "no-models", max_batch_size=1000,
                           prediction_log_db=load_mysql_settings({"MYSQL_HOST": "127.0.0.1", "MYSQL_USER": "u",
                                                                  "MYSQL_PASSWORD": "p", "MYSQL_DATABASE": "d"}))
    metrics = TestClient(create_app(settings)).get("/metrics")

    assert metrics.status_code == 503
    assert metrics.json()["detail"].startswith("model not available:")
