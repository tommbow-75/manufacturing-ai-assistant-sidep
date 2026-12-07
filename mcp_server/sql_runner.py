"""Run one SQL statement for query_sql with the read-only account (D31, ADR-011).

run_select(settings, sql) opens a short connection, runs the statement under a server-side
time limit and returns the column names and up to row_limit rows as JSON-friendly values.

It runs whatever it is given; deciding what may run is the SQL guard's job
(mcp_server/sql_guard.py). What it may *do* is decided by MySQL: the account can only
SELECT from the whitelisted tables, so a write that slipped past the guard still fails
here with "command denied" (error 1142).

Two time limits, because they stop different things:
- max_execution_time (server side, milliseconds, per session): MySQL itself interrupts the
  SELECT and frees the thread; the client gets error 3024. This is the real limit.
- read_timeout (client side, PyMySQL socket): the client stops waiting. The query would
  keep running on the server, so it is only a backstop a few seconds later, for cases
  max_execution_time does not cover (a waiting lock, a hung network).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal
from typing import Any

import pymysql
from pymysql.constants import FIELD_TYPE

from common.config import MySQLSettings
from common.db import connect

DEFAULT_TIMEOUT_S = 5
DEFAULT_ROW_LIMIT = 200
CLIENT_GRACE_S = 3  # read_timeout = timeout_s + this: the server limit always fires first

_SERVER_TIMEOUT = 3024   # ER_QUERY_TIMEOUT: maximum statement execution time exceeded
_INTERRUPTED = 1317      # ER_QUERY_INTERRUPTED
_LOST_CONNECTION = 2013  # CR_SERVER_LOST: PyMySQL's read_timeout fired


class QueryTimeoutError(Exception):
    """The statement ran longer than the time limit and was stopped."""


class QueryFailedError(Exception):
    """MySQL refused or failed the statement; `code` is the MySQL error number."""

    def __init__(self, code: int | None, message: str):
        self.code = code
        self.message = message
        super().__init__(f"MySQL error {code}: {message}" if code else message)


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]   # at most row_limit rows, values ready for json.dumps
    row_count: int          # len(rows)
    truncated: bool         # the statement produced more than row_limit rows
    elapsed_ms: int


def run_select(
    settings: MySQLSettings,
    sql: str,
    *,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    row_limit: int = DEFAULT_ROW_LIMIT,
) -> QueryResult:
    """Run `sql` with `settings` (the read-only account) and return at most row_limit rows."""
    started = time.monotonic()
    try:
        conn = connect(
            settings,
            autocommit=True,
            read_timeout=timeout_s + CLIENT_GRACE_S,
            init_command=f"SET SESSION max_execution_time = {int(timeout_s * 1000)}",
        )
    except pymysql.err.MySQLError as exc:
        raise _translate(exc, timeout_s) from None
    try:
        # A buffered cursor: PyMySQL reads the whole result. The guard's LIMIT (row_limit + 1)
        # is what keeps it small; the runner then returns at most row_limit rows.
        with conn.cursor() as cur:
            cur.execute(sql)
            description = cur.description or ()
            raw_rows = cur.fetchmany(row_limit + 1) if description else []
    except pymysql.err.MySQLError as exc:
        raise _translate(exc, timeout_s) from None
    finally:
        conn.close()
    elapsed_ms = round((time.monotonic() - started) * 1000)

    json_columns = {i for i, col in enumerate(description) if col[1] == FIELD_TYPE.JSON}
    rows = [
        [_json_friendly(value, is_json=i in json_columns) for i, value in enumerate(row)]
        for row in raw_rows[:row_limit]
    ]
    return QueryResult(
        columns=[col[0] for col in description],
        rows=rows,
        row_count=len(rows),
        truncated=len(raw_rows) > row_limit,
        elapsed_ms=elapsed_ms,
    )


def _translate(exc: pymysql.err.MySQLError, timeout_s: int) -> Exception:
    code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    message = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
    if code in (_SERVER_TIMEOUT, _INTERRUPTED, _LOST_CONNECTION):
        unit = "second" if timeout_s == 1 else "seconds"
        return QueryTimeoutError(
            f"The query was stopped after {timeout_s} {unit} (MySQL error {code}: {message})."
        )
    return QueryFailedError(code, message)


def _json_friendly(value: Any, *, is_json: bool = False) -> Any:
    if value is None:
        return None
    if is_json:
        return json.loads(value)
    if isinstance(value, Decimal):
        # SUM()/COUNT() of integers come back as DECIMAL without decimals: keep them integers.
        return int(value) if value.as_tuple().exponent >= 0 else float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, dt_time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        try:
            return bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            return bytes(value).hex()
    if isinstance(value, set):
        return sorted(value)
    return value
