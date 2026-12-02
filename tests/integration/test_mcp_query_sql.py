"""Spec for the query_sql MCP tool, seen from an MCP client (D30, D31, ADR-011).

The client is the official SDK's `mcp.Client`, connected to the server object in the same
process (in-memory: no subprocess, no JSON framing to set up). It goes through the same
tool listing, argument validation and result conversion as a stdio client; stdio itself
is covered by test_mcp_stdio.py.

Test data (application account), counted by hand: machine 3 has udi 2, 3, 5 with
failures 1, 0, 1 -> 3 readings, 2 failures, failure rate 0.6667.
"""

import json
from datetime import datetime

import anyio
import pytest
from mcp import Client

from common.config import McpSettings, load_mysql_readonly_settings
from mcp_server.server import create_server

pytestmark = pytest.mark.integration

ROWS = [
    (1, 1, datetime(2026, 10, 1, 0, 0), 0),
    (2, 3, datetime(2026, 10, 1, 0, 1), 1),
    (3, 3, datetime(2026, 10, 1, 0, 2), 0),
    (4, 2, datetime(2026, 10, 2, 0, 0), 1),
    (5, 3, datetime(2026, 10, 2, 0, 1), 1),
]
SLOW_SQL = "SELECT COUNT(*) FROM " + ", ".join(f"machines m{i}" for i in range(9)) + \
    " WHERE " + " + ".join(f"m{i}.machine_id" for i in range(9)) + " = 0"


@pytest.fixture
def settings(mysql_test_conn, tmp_path):
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
        cur.execute(
            "INSERT INTO etl_runs (run_id, source_file, file_sha256, status, rows_read, rows_rejected, quality_report) "
            "VALUES (7, 'data/raw/ai4i2020.csv', %s, 'success', 5, 2, %s)",
            ("0" * 64, '{"warnings": {"failure_without_mode": {"count": 9}}}'),
        )
        cur.executemany(
            "INSERT INTO sensor_readings (udi, machine_id, reading_ts, machine_failure, air_temp_k, quality_type, "
            "process_temp_k, rotational_speed_rpm, torque_nm, tool_wear_min, product_id, twf, hdf, pwf, osf, rnf, "
            "row_hash, etl_run_id) VALUES (%s, %s, %s, %s, 298.1, 'M', 308.6, 1500, 40.0, 0, 'M1', 0, 0, 0, 0, 0, %s, 7)",
            [(*row, "0" * 64) for row in ROWS],
        )
    return McpSettings(readonly_db=load_mysql_readonly_settings(test=True), unavailable_reason=None,
                       log_dir=tmp_path / "logs")


def call(settings, *calls):
    """Run (tool, arguments) calls against a fresh server; return the results in order."""
    async def main():
        async with Client(create_server(settings)) as client:
            return [await client.call_tool(name, args) for name, args in calls]
    return anyio.run(main)


def text_of(result) -> str:
    return "".join(block.text for block in result.content)


def log_records(settings) -> list[dict]:
    path = settings.log_dir / "query_sql.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# --- the tool listing -------------------------------------------------------------------


def test_the_server_lists_query_sql_with_a_description_of_the_tables(settings):
    async def main():
        async with Client(create_server(settings)) as client:
            return (await client.list_tools()).tools
    tools = {t.name: t for t in anyio.run(main)}

    assert "query_sql" in tools  # the other tools: test_mcp_predict_tools.py, test_mcp_search_sop.py
    description = tools["query_sql"].description
    for expected in [
        "sensor_readings", "machines", "etl_runs", "prediction_logs",   # the four tables
        "SIMULATED", "ADR-003", "MAX(reading_ts)",                        # simulated columns, how to read "recent"
        "$.warnings.failure_without_mode.count",                         # quality report JSON paths
        "failure_probability",                                           # prediction_logs columns
        "JSON_EXTRACT", "INTERVAL 7 DAY",                                # MySQL dialect hints
        "200 rows", "5 seconds",                                         # limits
    ]:
        assert expected in description, expected
    assert "etl_rejects" in description  # named as *not* available, with the reason
    assert tools["query_sql"].input_schema["required"] == ["sql"]


# --- results ----------------------------------------------------------------------------


def test_a_valid_query_returns_columns_rows_and_the_truncation_flag(settings):
    (result,) = call(settings, ("query_sql", {"sql": (
        "SELECT machine_id, COUNT(*) AS readings, SUM(machine_failure) AS failures, "
        "ROUND(AVG(machine_failure), 4) AS failure_rate FROM sensor_readings WHERE machine_id = 3 GROUP BY machine_id")}))

    assert result.is_error is False
    data = result.structured_content
    assert data["columns"] == ["machine_id", "readings", "failures", "failure_rate"]
    assert data["rows"] == [[3, 3, 2, 0.6667]]
    assert (data["row_count"], data["truncated"], data["row_limit"]) == (1, False, 200)
    assert json.loads(text_of(result)) == data  # the text the LLM reads carries the same data


def test_more_than_200_rows_are_cut_and_the_answer_says_so(settings):
    # 10 x 10 x 10 = 1,000 rows from the 10 machines.
    (result,) = call(settings, ("query_sql", {"sql": (
        "SELECT a.machine_id AS a, b.machine_id AS b, c.machine_id AS c "
        "FROM machines a, machines b, machines c ORDER BY a, b, c")}))

    data = result.structured_content
    assert result.is_error is False
    assert (data["row_count"], data["truncated"]) == (200, True)
    assert data["rows"][0] == [1, 1, 1]
    assert data["rows"][-1] == [2, 10, 10]  # rows 101-200 all have a = 2
    assert "200" in data["note"]


def test_a_rejected_query_is_an_error_result_with_the_reason_and_the_server_keeps_working(settings):
    dropped, after = call(
        settings,
        ("query_sql", {"sql": "DROP TABLE sensor_readings"}),
        ("query_sql", {"sql": "SELECT COUNT(*) AS n FROM sensor_readings"}),
    )

    assert dropped.is_error is True
    assert text_of(dropped).startswith("Rejected by the SQL check: Only SELECT queries are allowed")
    assert after.is_error is False
    assert after.structured_content["rows"] == [[5]]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("UPDATE machines SET machine_name = 'x'", "Only SELECT queries are allowed"),
        ("SELECT 1; DROP TABLE machines", "Only one statement is allowed"),
        ("SELECT * FROM machines -- WHERE machine_id = 3", "Comments and optimizer hints"),
        ("SELECT raw_line FROM etl_rejects", "Table `etl_rejects` is not available"),
    ],
)
def test_every_kind_of_rejection_reaches_the_client_as_readable_text(settings, sql, expected):
    (result,) = call(settings, ("query_sql", {"sql": sql}))

    assert result.is_error is True
    assert expected in text_of(result)


def test_a_mysql_error_is_reported_with_its_code(settings):
    (result,) = call(settings, ("query_sql", {"sql": "SELECT no_such_column FROM machines"}))

    assert result.is_error is True
    assert "MySQL error 1054" in text_of(result)
    assert "no_such_column" in text_of(result)


def test_a_slow_query_is_stopped_after_5_seconds(settings):
    (result,) = call(settings, ("query_sql", {"sql": SLOW_SQL}))

    assert result.is_error is True
    assert "stopped after 5 seconds" in text_of(result)
    assert 5000 <= log_records(settings)[-1]["elapsed_ms"] < 8000


def test_without_the_readonly_account_the_tool_says_what_to_configure(tmp_path):
    settings = McpSettings(readonly_db=None, log_dir=tmp_path,
                           unavailable_reason="Missing required setting(s): MYSQL_READONLY_USER")
    (result,) = call(settings, ("query_sql", {"sql": "SELECT 1"}))

    assert result.is_error is True
    assert "MYSQL_READONLY_USER" in text_of(result)


# --- the call log -----------------------------------------------------------------------


def test_every_call_is_logged_with_its_sql_outcome_and_timing(settings):
    call(
        settings,
        ("query_sql", {"sql": "SELECT udi FROM sensor_readings ORDER BY udi"}),
        ("query_sql", {"sql": "DROP TABLE machines"}),
        ("query_sql", {"sql": "SELECT no_such_column FROM machines"}),
    )
    ok, rejected, failed = log_records(settings)

    assert ok["tool"] == "query_sql"
    assert datetime.fromisoformat(ok["ts"]).tzinfo is not None
    assert ok["sql"] == "SELECT udi FROM sensor_readings ORDER BY udi"
    assert ok["status"] == "ok"
    assert ok["executed_sql"] == "SELECT udi FROM sensor_readings ORDER BY udi LIMIT 201"
    assert (ok["row_count"], ok["truncated"], ok["error"]) == (5, False, None)
    assert ok["elapsed_ms"] >= 0

    assert rejected["status"] == "rejected"
    assert rejected["sql"] == "DROP TABLE machines"
    assert "Only SELECT" in rejected["reason"]
    assert rejected["executed_sql"] is None

    assert failed["status"] == "error"
    assert "1054" in failed["error"]


# --- the description matches the database ------------------------------------------------


def test_the_documented_columns_are_exactly_the_columns_of_the_tables(mysql_test_conn):
    from mcp_server.schema_doc import TABLE_DOCS

    with mysql_test_conn.cursor() as cur:
        cur.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = DATABASE() ORDER BY table_name, ordinal_position"
        )
        actual: dict[str, list[str]] = {}
        for table, column in cur.fetchall():
            actual.setdefault(table, []).append(column)

    for doc in TABLE_DOCS:
        assert list(doc.columns) == actual[doc.name], doc.name
