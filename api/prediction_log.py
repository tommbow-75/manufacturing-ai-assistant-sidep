"""The prediction log (D21): one prediction_logs row per reading answered by POST /predict.

    log = PredictionLog(settings)                        # MySQLSettings, or None: logging off
    log.write(request_id, model, readings, probabilities)  # never raises; one warning on failure
    log.latest(model_version, limit)                     # newest first; PredictionLogUnavailable

Writing is best effort: the caller already has its answer (the API writes in a background
task, after the response is sent), so a database that is down, slow or refuses the account
costs one warning line, never a failed prediction. Each write opens its own short-lived
connection with short timeouts, so a database that does not answer holds a worker thread
for at most a few seconds and never piles up stale connections.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import pymysql

from common.config import MySQLSettings
from common.db import connect
from ml.features import RAW_COLUMNS

log = logging.getLogger("uvicorn.error")  # printed with uvicorn's own log lines

CONNECT_TIMEOUT_S = 2  # a database that does not answer: give up after 2 s
QUERY_TIMEOUT_S = 5    # read / write timeout once connected

_INSERT = (
    "INSERT INTO prediction_logs (request_id, item_index, model_version, "
    + ", ".join(RAW_COLUMNS)
    + ", failure_probability, threshold, failure_predicted) VALUES ("
    + ", ".join(["%s"] * (3 + len(RAW_COLUMNS) + 3))
    + ")"
)
_LATEST = (
    "SELECT " + ", ".join(RAW_COLUMNS) + ", failure_probability FROM prediction_logs "
    "WHERE model_version = %s ORDER BY log_id DESC LIMIT %s"
)


class PredictionLogUnavailable(RuntimeError):
    """The prediction log cannot be read: not configured, or the database cannot be reached."""


class PredictionLog:
    def __init__(self, settings: MySQLSettings | None):
        self.settings = settings

    @property
    def enabled(self) -> bool:
        return self.settings is not None

    def write(self, request_id: str, model_version: str, threshold: float,
              readings: Sequence[dict], probabilities: Sequence[float]) -> None:
        """Insert one row per reading, in one transaction. Logs a warning instead of raising."""
        if self.settings is None:
            return
        rows = [
            (request_id, i, model_version, *(reading[c] for c in RAW_COLUMNS), p, threshold, p >= threshold)
            for i, (reading, p) in enumerate(zip(readings, probabilities))
        ]
        try:
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.executemany(_INSERT, rows)
                conn.commit()
            finally:
                conn.close()
        except (pymysql.err.MySQLError, OSError) as exc:
            log.warning("prediction log not written (%d reading(s) of request %s): %s: %s",
                        len(rows), request_id, type(exc).__name__, exc)

    def latest(self, model_version: str, limit: int) -> list[dict]:
        """The newest `limit` logged readings of `model_version` (raw columns + failure_probability)."""
        if self.settings is None:
            raise PredictionLogUnavailable("no database configured (MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD, "
                                           "MYSQL_DATABASE), so predictions are not logged")
        try:
            conn = self._connect()
            try:
                with conn.cursor(pymysql.cursors.DictCursor) as cur:
                    cur.execute(_LATEST, (model_version, limit))
                    return list(cur.fetchall())
            finally:
                conn.close()
        except (pymysql.err.MySQLError, OSError) as exc:
            raise PredictionLogUnavailable(f"cannot read prediction_logs: {type(exc).__name__}: {exc}") from exc

    def _connect(self):
        return connect(self.settings, connect_timeout=CONNECT_TIMEOUT_S,
                       read_timeout=QUERY_TIMEOUT_S, write_timeout=QUERY_TIMEOUT_S)
