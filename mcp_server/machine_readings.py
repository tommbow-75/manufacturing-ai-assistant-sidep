"""The newest readings of one machine, for predict_machine_risk (ticket 14).

    fetch_recent_readings(readonly_db, machine_id=3, last_n=10) -> [MachineReading], oldest first

Reads with the read-only account of query_sql (D31, ADR-011): this tool needs nothing more
than SELECT on sensor_readings. Unlike query_sql, the SQL is fixed here and the values are
bound parameters, so there is nothing for an LLM to inject.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pymysql

from common.config import MySQLSettings
from common.db import connect
from ml.features import RAW_COLUMNS

CONNECT_TIMEOUT_S = 2
QUERY_TIMEOUT_S = 5

# idx_readings_machine_ts (machine_id, reading_ts) serves the WHERE and the ORDER BY.
_RECENT = (
    "SELECT udi, reading_ts, " + ", ".join(RAW_COLUMNS) + " FROM sensor_readings"
    " WHERE machine_id = %s ORDER BY reading_ts DESC, udi DESC LIMIT %s"
)
_FLOAT_COLUMNS = ("air_temp_k", "process_temp_k", "torque_nm")


class ReadingsUnavailableError(Exception):
    """The database could not be read; the message says why."""


@dataclass(frozen=True)
class MachineReading:
    udi: int
    reading_ts: str          # simulated (ADR-003), "YYYY-MM-DD HH:MM:SS"
    reading: dict[str, Any]  # the six raw columns, JSON-ready: the body of one /predict reading


def fetch_recent_readings(db: MySQLSettings, machine_id: int, last_n: int) -> list[MachineReading]:
    """The last_n newest readings of machine_id, returned oldest first (empty: none stored)."""
    try:
        conn = connect(db, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S, read_timeout=QUERY_TIMEOUT_S,
                       init_command=f"SET SESSION max_execution_time = {QUERY_TIMEOUT_S * 1000}")
        try:
            with conn.cursor() as cur:
                cur.execute(_RECENT, (machine_id, last_n))
                rows = cur.fetchall()
        finally:
            conn.close()
    except (pymysql.err.MySQLError, OSError) as exc:
        raise ReadingsUnavailableError(
            f"cannot read sensor_readings at {db.host}:{db.port} as {db.user}: {type(exc).__name__}: {exc}"
        ) from None
    return [_reading(row) for row in reversed(rows)]


def _reading(row: tuple) -> MachineReading:
    udi, ts, *values = row
    reading: dict[str, Any] = {}
    for column, value in zip(RAW_COLUMNS, values):
        if column == "quality_type":
            reading[column] = str(value)
        elif column in _FLOAT_COLUMNS:
            reading[column] = float(value)  # DECIMAL -> a JSON number
        else:
            reading[column] = int(value)
    stamp = ts.isoformat(sep=" ") if isinstance(ts, datetime) else str(ts)
    return MachineReading(udi=int(udi), reading_ts=stamp, reading=reading)
