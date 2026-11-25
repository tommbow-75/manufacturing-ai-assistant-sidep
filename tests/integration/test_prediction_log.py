"""Spec for the prediction log (D21): every reading answered by POST /predict becomes one
row of prediction_logs, and a database that cannot be reached never breaks /predict.

The API runs in-process (TestClient) against the test database. TestClient returns only
after the response's background tasks have run, so the rows are there when post() returns.
A broken database is a real one: a closed port, or a wrong password; nothing is mocked.
"""

import logging
import socket
import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from common.config import ApiSettings, load_mysql_settings
from model_fixtures import NORMAL_READING, OVERSTRAIN_READING, write_model_dir

pytestmark = pytest.mark.integration

THRESHOLD = 0.37
COLUMNS = (
    "request_id, item_index, model_version, quality_type, air_temp_k, process_temp_k, "
    "rotational_speed_rpm, torque_nm, tool_wear_min, failure_probability, threshold, failure_predicted"
)


@pytest.fixture
def db(mysql_test_conn):
    """The test database with an empty prediction_logs; autocommit, so it sees the API's commits."""
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        cur.execute("DELETE FROM prediction_logs")
    return mysql_test_conn


@pytest.fixture
def settings(tmp_path, trained_small_model):
    folder = write_model_dir(tmp_path / "models", trained_small_model, version="test-logreg-1", threshold=THRESHOLD)
    return ApiSettings(model_dir=folder, max_batch_size=1000, prediction_log_db=load_mysql_settings(test=True))


def rows(db):
    with db.cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM prediction_logs ORDER BY log_id")
        return cur.fetchall()


def closed_port() -> int:
    """A local port nothing listens on: connecting is refused at once."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_every_reading_of_a_request_is_one_row_with_input_answer_and_model(db, settings):
    client = TestClient(create_app(settings))
    body = client.post("/predict", json={"readings": [NORMAL_READING, OVERSTRAIN_READING]}).json()

    p0, p1 = (p["failure_probability"] for p in body["predictions"])
    request_id = body["request_id"]
    assert uuid.UUID(request_id).version == 4
    assert rows(db) == (
        (request_id, 0, "test-logreg-1", "M", 298.1, 308.6, 1551, 42.8, 0, p0, THRESHOLD, 0),
        (request_id, 1, "test-logreg-1", "L", 299.0, 309.2, 1210, 68.0, 240, p1, THRESHOLD, 1),
    )


def test_each_request_gets_its_own_request_id(db, settings):
    client = TestClient(create_app(settings))
    first = client.post("/predict", json={"readings": [NORMAL_READING]}).json()["request_id"]
    second = client.post("/predict", json={"readings": [NORMAL_READING, NORMAL_READING]}).json()["request_id"]

    assert first != second
    assert [(r[0], r[1]) for r in rows(db)] == [(first, 0), (second, 0), (second, 1)]


def test_rejected_requests_are_not_logged(db, settings):
    client = TestClient(create_app(settings))
    response = client.post("/predict", json={"readings": [{**NORMAL_READING, "torque_nm": 999}]})

    assert response.status_code == 422
    assert rows(db) == ()


def test_the_predicted_at_time_is_filled_in(db, settings):
    client = TestClient(create_app(settings))
    client.post("/predict", json={"readings": [NORMAL_READING]})

    with db.cursor() as cur:
        cur.execute("SELECT TIMESTAMPDIFF(SECOND, predicted_at, NOW(3)) FROM prediction_logs")
        (age,) = cur.fetchone()
    assert 0 <= age < 60


@pytest.mark.parametrize("broken", ["closed port", "wrong password"])
def test_a_database_that_cannot_be_reached_never_breaks_predict(db, settings, caplog, broken):
    log_db = settings.prediction_log_db
    log_db = replace(log_db, port=closed_port()) if broken == "closed port" else replace(log_db, password="wrong")
    client = TestClient(create_app(replace(settings, prediction_log_db=log_db)))

    with caplog.at_level(logging.WARNING):
        response = client.post("/predict", json={"readings": [NORMAL_READING, OVERSTRAIN_READING]})

    assert response.status_code == 200
    assert [p["failure_predicted"] for p in response.json()["predictions"]] == [False, True]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "prediction log not written" in warnings[0].getMessage()
    assert "wrong" not in warnings[0].getMessage()  # never the password
    assert rows(db) == ()
