"""Where the dashboard's numbers come from (D22): MySQL for history, the prediction API for
risk scores and drift.

    latest_readings(db)               # each machine's newest reading (sensor_readings)
    failure_rate_trend(db, 24)        # readings / failures / rate per machine and time bucket
    power_series(db, machine_id=3)    # power [W] per reading, in time order, for the SPC chart
    predict_risk(api_url, readings)   # one POST /predict for all machines
    drift_metrics(api_url)            # GET /metrics as the API returns it
    machine_vs_rest(trend, focus=3)   # machine 3 against the pooled other machines

Every fetch returns a Fetched: `data`, or `error` saying why it is unavailable. A source
that is down never raises into the page: the page shows the reason in that one section
and draws the others (ticket 09). Connections are short-lived with short timeouts, so a
database or an API that does not answer delays the page by seconds, not minutes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import pandas as pd
import pymysql

from common.config import MySQLSettings
from common.db import connect
from ml.features import RAW_COLUMNS, power_w

DB_CONNECT_TIMEOUT_S = 2
DB_READ_TIMEOUT_S = 10
API_TIMEOUT_S = 5.0
NO_DATABASE = ("no database configured (MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE): "
               "copy .env.example to .env")

_FLOAT_COLUMNS = ("air_temp_k", "process_temp_k", "torque_nm")
_LATEST = (
    "SELECT machine_id, udi, reading_ts, " + ", ".join(RAW_COLUMNS) + " FROM ("
    " SELECT *, ROW_NUMBER() OVER (PARTITION BY machine_id ORDER BY reading_ts DESC, udi DESC) AS newest"
    " FROM sensor_readings) AS ranked WHERE newest = 1 ORDER BY machine_id"
)
# Buckets start at midnight and every bucket_hours after it (bucket_hours divides 24).
_TREND = (
    "SELECT DATE(reading_ts) + INTERVAL (HOUR(reading_ts) DIV %(h)s) * %(h)s HOUR AS bucket_start,"
    " machine_id, COUNT(*) AS readings, SUM(machine_failure) AS failures"
    " FROM sensor_readings GROUP BY bucket_start, machine_id ORDER BY bucket_start, machine_id"
)
_POWER = "SELECT udi, machine_id, reading_ts, torque_nm, rotational_speed_rpm FROM sensor_readings"


@dataclass(frozen=True)
class Fetched:
    """The data of one dashboard section, or why it is unavailable."""

    data: Any = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class RiskScores:
    request_id: str        # the batch in prediction_logs
    model_version: str
    threshold: float
    probabilities: list[float]  # one per reading sent, in order
    predicted: list[bool]


# --- MySQL -------------------------------------------------------------------------------


def latest_readings(db: MySQLSettings | None) -> Fetched:
    """One row per machine: its newest reading (ties on reading_ts: the higher udi)."""
    def build(rows):
        df = pd.DataFrame(rows, columns=["machine_id", "udi", "reading_ts", *RAW_COLUMNS])
        return _floats(df, _FLOAT_COLUMNS)
    return _query(db, _LATEST, None, build)


def failure_rate_trend(db: MySQLSettings | None, bucket_hours: int = 24) -> Fetched:
    """Readings, failures and failure_rate (0..1) per time bucket and machine."""
    if bucket_hours < 1 or 24 % bucket_hours:
        raise ValueError(f"bucket_hours must divide 24, got {bucket_hours}")

    def build(rows):
        df = pd.DataFrame(rows, columns=["bucket_start", "machine_id", "readings", "failures"])
        df["bucket_start"] = pd.to_datetime(df["bucket_start"])
        df[["readings", "failures"]] = df[["readings", "failures"]].astype(int)
        df["failure_rate"] = df["failures"] / df["readings"]
        return df
    return _query(db, _TREND, {"h": bucket_hours}, build)


def power_series(db: MySQLSettings | None, machine_id: int | None = None) -> Fetched:
    """Power [W] of every reading (of one machine, or of all), ordered by reading_ts, udi."""
    sql, args = _POWER, None
    if machine_id is not None:
        sql, args = sql + " WHERE machine_id = %s", (machine_id,)

    def build(rows):
        df = pd.DataFrame(rows, columns=["udi", "machine_id", "reading_ts", "torque_nm", "rotational_speed_rpm"])
        df = _floats(df, ("torque_nm",))
        df["power_w"] = power_w(df["torque_nm"], df["rotational_speed_rpm"].astype(float))
        return df
    return _query(db, sql + " ORDER BY reading_ts, udi", args, build)


def machine_vs_rest(trend: pd.DataFrame, focus: int) -> pd.DataFrame:
    """Per bucket: the focus machine ("focus") and all other machines pooled ("rest")."""
    grouped = (trend.assign(group=(trend["machine_id"] == focus).map({True: "focus", False: "rest"}))
               .groupby(["bucket_start", "group"], as_index=False)[["readings", "failures"]].sum())
    grouped["failure_rate"] = grouped["failures"] / grouped["readings"]
    return grouped.sort_values(["bucket_start", "group"], ignore_index=True)


def _query(db: MySQLSettings | None, sql: str, args, build) -> Fetched:
    if db is None:
        return Fetched(error=NO_DATABASE)
    try:
        conn = connect(db, connect_timeout=DB_CONNECT_TIMEOUT_S,
                       read_timeout=DB_READ_TIMEOUT_S, write_timeout=DB_READ_TIMEOUT_S)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall()
        finally:
            conn.close()
    except (pymysql.err.MySQLError, OSError) as exc:
        return Fetched(error=f"cannot read the database at {db.host}:{db.port}: {type(exc).__name__}: {exc}")
    return Fetched(data=build(list(rows)))


def _floats(df: pd.DataFrame, columns) -> pd.DataFrame:
    for column in columns:  # DECIMAL -> float, so values are JSON numbers and plot as numbers
        df[column] = [float(v) for v in df[column]]
    return df


# --- prediction API ----------------------------------------------------------------------


def predict_risk(api_url: str, readings: pd.DataFrame) -> Fetched:
    """Score every reading with one POST /predict. Only the raw columns are sent (D20)."""
    body = {"readings": [_json_reading(row) for row in readings[RAW_COLUMNS].itertuples(index=False)]}
    fetched = _call_api("POST", f"{api_url}/predict", json=body)
    if not fetched.ok:
        return fetched
    answer = fetched.data
    try:
        predictions = answer["predictions"]
        risk = RiskScores(
            request_id=answer["request_id"], model_version=answer["model_version"],
            threshold=float(answer["threshold"]),
            probabilities=[float(p["failure_probability"]) for p in predictions],
            predicted=[bool(p["failure_predicted"]) for p in predictions],
        )
    except (KeyError, TypeError, ValueError) as exc:
        return Fetched(error=f"unexpected answer from {api_url}/predict: {type(exc).__name__}: {exc}")
    if len(risk.probabilities) != len(body["readings"]):
        return Fetched(error=f"{api_url}/predict answered {len(risk.probabilities)} predictions "
                             f"for {len(body['readings'])} readings")
    return Fetched(data=risk)


def drift_metrics(api_url: str) -> Fetched:
    """GET /metrics: overall_level, samples, min_samples, window_size, items[...]."""
    fetched = _call_api("GET", f"{api_url}/metrics")
    if fetched.ok and not {"overall_level", "items", "samples"} <= set(fetched.data):
        return Fetched(error=f"unexpected answer from {api_url}/metrics")
    return fetched


def _call_api(method: str, url: str, **kwargs) -> Fetched:
    base = url.rsplit("/", 1)[0]
    try:
        response = httpx.request(method, url, timeout=API_TIMEOUT_S, **kwargs)
    except httpx.HTTPError as exc:
        return Fetched(error=f"cannot reach the prediction API at {base}: {type(exc).__name__}: {exc}")
    if response.status_code != 200:
        return Fetched(error=f"{url} answered HTTP {response.status_code}: {_detail(response)}")
    try:
        data = response.json()
    except ValueError:
        return Fetched(error=f"{url} did not answer JSON")
    if not isinstance(data, dict):
        return Fetched(error=f"{url} did not answer a JSON object")
    return Fetched(data=data)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return str(detail) if detail else response.text[:300]


def _json_reading(row) -> dict:
    reading = {}
    for column, value in zip(RAW_COLUMNS, row):
        if column == "quality_type":
            reading[column] = str(value)
        elif column in _FLOAT_COLUMNS:
            reading[column] = float(value)
        else:
            reading[column] = int(value)
    return reading
