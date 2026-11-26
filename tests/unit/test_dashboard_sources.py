"""Spec for the dashboard's data sources when things go wrong, and for its API client (D22).

Every fetch returns a Fetched: data, or the reason it is unavailable. A source that is
down must never raise into the page: the page shows the reason in that one section and
draws the others. Failures here are real: a port nothing listens on, an API without a
model, an API without a database. Nothing inside the dashboard is mocked.

The API runs for real (uvicorn in a thread, the small logistic model of model_fixtures.py,
threshold 0.37, no database): NORMAL_READING is far from a failure, OVERSTRAIN_READING
(worn tool under high torque) is the failure pattern the model was trained on.
"""

import socket
import threading
import time
from contextlib import contextmanager

import pandas as pd
import pytest
import uvicorn

from api.main import create_app
from common.config import ApiSettings, MySQLSettings
from dashboard.data import drift_metrics, failure_rate_trend, latest_readings, power_series, predict_risk
from model_fixtures import NORMAL_READING, OVERSTRAIN_READING


def closed_port() -> int:
    """A local port nothing listens on: connecting is refused at once."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def running_api(settings: ApiSettings):
    """The real prediction API on a free local port; yields its base URL."""
    port = closed_port()
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("the test API did not start")
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def api_url(model_dir):
    with running_api(ApiSettings(model_dir=model_dir, max_batch_size=1000)) as url:
        yield url


DOWN_DB = MySQLSettings(host="127.0.0.1", port=closed_port(), user="nobody", password="not-a-real-password",
                        database="factory")
DB_FETCHES = [latest_readings, failure_rate_trend, power_series]


@pytest.mark.parametrize("fetch", DB_FETCHES, ids=lambda f: f.__name__)
def test_a_database_that_refuses_the_connection_is_reported_not_raised(fetch):
    result = fetch(DOWN_DB)

    assert not result.ok
    assert result.data is None
    assert "cannot read the database" in result.error
    assert "not-a-real-password" not in result.error


@pytest.mark.parametrize("fetch", DB_FETCHES, ids=lambda f: f.__name__)
def test_without_database_settings_the_reason_names_the_missing_settings(fetch):
    result = fetch(None)

    assert not result.ok
    assert "MYSQL_HOST" in result.error


def test_an_api_nobody_listens_on_is_reported_for_risk_scores_and_drift():
    url = f"http://127.0.0.1:{closed_port()}"

    risk = predict_risk(url, pd.DataFrame([NORMAL_READING]))
    drift = drift_metrics(url)

    assert not risk.ok and not drift.ok
    assert f"cannot reach the prediction API at {url}" in risk.error
    assert f"cannot reach the prediction API at {url}" in drift.error


def test_risk_scores_come_from_one_batch_call_with_the_model_version_and_threshold(api_url):
    # extra columns (machine_id, reading time) are the dashboard's, never sent to the API
    readings = pd.DataFrame([NORMAL_READING, OVERSTRAIN_READING]).assign(machine_id=[1, 3], udi=[10, 11])

    result = predict_risk(api_url, readings)

    assert result.ok, result.error
    risk = result.data
    assert (risk.model_version, risk.threshold) == ("test-logreg-1", 0.37)
    assert len(risk.request_id) == 36
    assert risk.predicted == [False, True]
    assert risk.probabilities[0] < 0.37 <= risk.probabilities[1]


def test_an_api_without_a_model_is_reported_with_the_api_s_reason(tmp_path):
    with running_api(ApiSettings(model_dir=tmp_path / "empty", max_batch_size=1000)) as url:
        result = predict_risk(url, pd.DataFrame([NORMAL_READING]))

    assert not result.ok
    assert "HTTP 503" in result.error
    assert "model not available" in result.error


def test_drift_is_unavailable_with_the_api_s_reason_when_the_api_has_no_database(api_url):
    result = drift_metrics(api_url)

    assert not result.ok
    assert "HTTP 503" in result.error
    assert "prediction log not available" in result.error
