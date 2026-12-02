"""Spec for the MCP prediction tools (ticket 14, D32), seen from an MCP client.

    predict_machine_risk(machine_id, last_n)  newest readings of one machine -> POST /predict
    predict(readings)                          hypothetical readings          -> POST /predict

No database and no API: the readings come from a fake fetcher and /predict is an
httpx.MockTransport that answers like the real API (or fails like an API that is down).
The client is the SDK's in-memory mcp.Client, so argument validation is the real one.
"""

import json

import anyio
import httpx
import pytest
from mcp import Client

from common.config import McpSettings, MySQLSettings
from mcp_server.machine_readings import MachineReading, ReadingsUnavailableError
from mcp_server.server import create_server

READONLY = MySQLSettings(host="db.example", port=3306, user="mcp_readonly", password="x", database="factory")
THRESHOLD = 0.37


def reading(torque: float, wear: int = 100) -> dict:
    return {"quality_type": "M", "air_temp_k": 300.0, "process_temp_k": 310.0,
            "rotational_speed_rpm": 1500, "torque_nm": torque, "tool_wear_min": wear}


def machine_readings(n: int) -> list[MachineReading]:
    """n readings, oldest first, torque 30, 31, ... so the fake API's score rises with time."""
    return [MachineReading(udi=100 + i, reading_ts=f"2026-10-07 {i:02d}:00:00", reading=reading(30.0 + i))
            for i in range(n)]


class FakeApi:
    """POST /predict: probability = torque / 100; records every request body."""

    def __init__(self, status: int = 200, body: dict | None = None):
        self.requests: list[dict] = []
        self.status, self.body = status, body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/predict"
        payload = json.loads(request.content)
        self.requests.append(payload)
        if self.status != 200:
            return httpx.Response(self.status, json=self.body)
        probs = [r["torque_nm"] / 100 for r in payload["readings"]]
        return httpx.Response(200, json={
            "request_id": "req-1", "model_version": "test-model", "threshold": THRESHOLD,
            "predictions": [{"failure_probability": p, "failure_predicted": p >= THRESHOLD} for p in probs],
        })


def down(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("[Errno 111] Connection refused", request=request)


@pytest.fixture
def settings(tmp_path):
    return McpSettings(readonly_db=READONLY, unavailable_reason=None, log_dir=tmp_path / "logs",
                       api_url="http://api.test")


def call(settings, name, args, *, api=None, fetch=None):
    fetch = fetch or (lambda db, machine_id, last_n: machine_readings(last_n))
    options = {"fetch_readings": fetch, "transport": httpx.MockTransport(api or FakeApi())}

    async def main():
        async with Client(create_server(settings, predict_options=options)) as client:
            return await client.call_tool(name, args)
    return anyio.run(main)


def text_of(result) -> str:
    return "".join(block.text for block in result.content)


def log_records(settings, tool) -> list[dict]:
    return [json.loads(line) for line in (settings.log_dir / f"{tool}.log").read_text(encoding="utf-8").splitlines()]


# --- the tool listing -------------------------------------------------------------------


def test_the_server_lists_both_prediction_tools_with_their_limits(settings):
    async def main():
        async with Client(create_server(settings)) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    tools = anyio.run(main)

    risk = tools["predict_machine_risk"].input_schema["properties"]
    assert (risk["machine_id"]["minimum"], risk["machine_id"]["maximum"]) == (1, 10)
    assert (risk["last_n"]["minimum"], risk["last_n"]["maximum"], risk["last_n"]["default"]) == (1, 50, 10)
    assert tools["predict"].input_schema["properties"]["readings"]["maxItems"] == 20
    # the descriptions point each question to the right tool
    assert "Do NOT use it for hypothetical values" in tools["predict_machine_risk"].description
    assert "predict_machine_risk" in tools["predict"].description


# --- predict_machine_risk ---------------------------------------------------------------


def test_machine_risk_scores_the_newest_readings_through_the_api(settings):
    api = FakeApi()
    asked = []

    def fetch(db, machine_id, last_n):
        asked.append((db.user, machine_id, last_n))
        return machine_readings(last_n)

    result = call(settings, "predict_machine_risk", {"machine_id": 3, "last_n": 5}, api=api, fetch=fetch)

    assert not result.is_error, text_of(result)
    assert asked == [("mcp_readonly", 3, 5)]          # read with the read-only account
    assert len(api.requests) == 1                      # one POST /predict for all readings
    assert api.requests[0]["readings"][0] == reading(30.0)  # only the six raw fields are sent
    data = result.structured_content
    assert data["machine_id"] == 3 and data["readings_used"] == 5
    assert data["latest"]["udi"] == 104 and data["latest"]["failure_probability"] == 0.34
    assert data["latest"]["failure_predicted"] is False
    assert data["max"]["udi"] == 104
    assert data["flagged"] == 0                        # 0.30 ... 0.34, all below 0.37
    assert data["mean_failure_probability"] == 0.32
    assert data["threshold"] == THRESHOLD and data["model_version"] == "test-model"
    assert data["period"] == {"from": "2026-10-07 00:00:00", "to": "2026-10-07 04:00:00"}
    assert "simulated" in data["note"]
    assert "below the threshold 0.3700" in data["summary"]


def test_machine_risk_counts_the_readings_at_or_above_the_threshold(settings):
    result = call(settings, "predict_machine_risk", {"machine_id": 3, "last_n": 12})
    data = result.structured_content
    assert data["flagged"] == 5                        # 0.37 (equal counts), 0.38 ... 0.41
    assert data["latest"]["failure_predicted"] is True
    assert "AT OR ABOVE the threshold 0.3700" in data["summary"]


def test_machine_risk_uses_ten_readings_by_default(settings):
    result = call(settings, "predict_machine_risk", {"machine_id": 1})
    assert result.structured_content["readings_used"] == 10


@pytest.mark.parametrize("args, field", [
    ({"machine_id": 0}, "machine_id"),
    ({"machine_id": 11}, "machine_id"),
    ({"machine_id": 3, "last_n": 0}, "last_n"),
    ({"machine_id": 3, "last_n": 51}, "last_n"),
])
def test_machine_risk_rejects_arguments_out_of_range_before_touching_anything(settings, args, field):
    api = FakeApi()

    def fetch(*_):
        raise AssertionError("the database must not be read")

    result = call(settings, "predict_machine_risk", args, api=api, fetch=fetch)

    assert result.is_error and field in text_of(result)
    assert api.requests == []


def test_machine_risk_says_when_the_api_is_down(settings):
    result = call(settings, "predict_machine_risk", {"machine_id": 3}, api=down)

    assert result.is_error
    text = text_of(result)
    assert "http://api.test is not reachable" in text and "docker compose --profile api up -d" in text
    assert log_records(settings, "predict_machine_risk")[-1]["status"] == "error"


def test_machine_risk_relays_an_api_without_a_model(settings):
    api = FakeApi(status=503, body={"detail": "model not available: models/current.json not found"})
    result = call(settings, "predict_machine_risk", {"machine_id": 3}, api=api)
    assert result.is_error and "no usable model" in text_of(result) and "current.json" in text_of(result)


def test_machine_risk_says_when_the_machine_has_no_readings(settings):
    result = call(settings, "predict_machine_risk", {"machine_id": 3}, fetch=lambda *_: [])
    assert result.is_error and "Machine 3 has no readings" in text_of(result)


def test_machine_risk_says_when_the_database_cannot_be_read(settings):
    def fetch(*_):
        raise ReadingsUnavailableError("cannot read sensor_readings at db.example:3306: OperationalError")

    result = call(settings, "predict_machine_risk", {"machine_id": 3}, fetch=fetch)
    assert result.is_error and "OperationalError" in text_of(result)


def test_machine_risk_without_the_readonly_account_explains_what_is_missing(settings, tmp_path):
    no_db = McpSettings(readonly_db=None, unavailable_reason="Missing required setting(s): MYSQL_READONLY_USER",
                        log_dir=tmp_path / "logs")
    result = call(no_db, "predict_machine_risk", {"machine_id": 3})
    assert result.is_error and "MYSQL_READONLY_USER" in text_of(result)


def test_machine_risk_logs_every_call(settings):
    call(settings, "predict_machine_risk", {"machine_id": 3, "last_n": 2})

    record = log_records(settings, "predict_machine_risk")[-1]
    assert record["tool"] == "predict_machine_risk" and record["status"] == "ok"
    assert (record["machine_id"], record["last_n"], record["readings_used"]) == (3, 2, 2)
    assert record["request_id"] == "req-1" and record["latest_probability"] == 0.31


# --- predict (what-if) ------------------------------------------------------------------


def test_predict_scores_hypothetical_readings_in_order(settings):
    api = FakeApi()
    result = call(settings, "predict", {"readings": [reading(60.0), reading(20.0)]}, api=api)

    assert not result.is_error, text_of(result)
    assert api.requests == [{"readings": [reading(60.0), reading(20.0)]}]
    data = result.structured_content
    assert data["hypothetical"] is True
    assert [p["failure_probability"] for p in data["predictions"]] == [0.6, 0.2]
    assert [p["failure_predicted"] for p in data["predictions"]] == [True, False]
    assert data["predictions"][0]["reading"] == reading(60.0)
    assert log_records(settings, "predict")[-1]["probabilities"] == [0.6, 0.2]


def test_predict_names_the_missing_sensor_fields(settings):
    api = FakeApi()
    partial = {"quality_type": "M", "torque_nm": 60.0, "rotational_speed_rpm": 1300}

    result = call(settings, "predict", {"readings": [partial]}, api=api)

    assert result.is_error
    text = text_of(result)
    for missing in ("air_temp_k", "process_temp_k", "tool_wear_min"):
        assert f"readings.0.{missing}" in text
    assert "Field required" in text
    assert api.requests == []


@pytest.mark.parametrize("bad, field", [
    ({"torque": 60.0}, "torque"),                 # a typo is refused, not silently dropped
    ({"torque_nm": 500.0}, "torque_nm"),          # outside the physical limits of the ETL
    ({"quality_type": "X"}, "quality_type"),
])
def test_predict_refuses_unknown_or_impossible_values(settings, bad, field):
    result = call(settings, "predict", {"readings": [{**reading(40.0), **bad}]})
    assert result.is_error and field in text_of(result)


def test_predict_refuses_an_empty_or_too_long_list(settings):
    assert call(settings, "predict", {"readings": []}).is_error
    assert call(settings, "predict", {"readings": [reading(40.0)] * 21}).is_error


def test_predict_says_when_the_api_is_down(settings):
    result = call(settings, "predict", {"readings": [reading(60.0)]}, api=down)
    assert result.is_error and "not reachable" in text_of(result)
    assert log_records(settings, "predict")[-1]["status"] == "error"


def test_predict_relays_a_refusal_of_the_api(settings):
    api = FakeApi(status=422, body={"detail": [{"loc": ["body", "readings"], "msg": "List should have at most 1000 items"}]})
    result = call(settings, "predict", {"readings": [reading(60.0)]}, api=api)
    assert result.is_error and "refused the readings" in text_of(result)
