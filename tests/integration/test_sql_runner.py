"""Spec for the query runner of query_sql (D31, ADR-011): run one SQL statement with the
read-only account, stop it after the time limit, return JSON-friendly rows.

The runner runs whatever it is given: the SQL guard sits in front of it in the tool. The
"bypassing the guard" tests below call it directly on purpose, to show the database
refuses writes and other tables on its own. That refusal is the real guarantee.

Test data (written with the application account), counted by hand:

    udi  machine  reading_ts         failure  air_temp_k
    1    1        2026-10-01 00:00   0        298.1
    2    3        2026-10-01 00:01   1        298.2
    3    3        2026-10-01 00:02   0        298.3
    4    2        2026-10-02 00:00   1        299.0
    5    3        2026-10-02 00:01   1        299.5
"""

import time
from datetime import datetime

import pytest

from common.config import load_mysql_readonly_settings
from mcp_server.sql_runner import QueryFailedError, QueryTimeoutError, run_select

pytestmark = pytest.mark.integration

ROWS = [
    (1, 1, datetime(2026, 10, 1, 0, 0), 0, 298.1),
    (2, 3, datetime(2026, 10, 1, 0, 1), 1, 298.2),
    (3, 3, datetime(2026, 10, 1, 0, 2), 0, 298.3),
    (4, 2, datetime(2026, 10, 2, 0, 0), 1, 299.0),
    (5, 3, datetime(2026, 10, 2, 0, 1), 1, 299.5),
]
REPORT = '{"warnings": {"failure_without_mode": {"count": 9}, "mode_without_failure": {"by_mode": {"rnf": 18}}}}'

# Nine copies of the 10-row machines table: 10^9 combinations, each one evaluated. Minutes
# of work for MySQL, so only the time limit ends it. (A bare COUNT(*) over a cross join is
# answered instantly by the optimizer, and SLEEP() is not stopped with an error.)
SLOW_SQL = "SELECT COUNT(*) FROM " + ", ".join(f"machines m{i}" for i in range(9)) + \
    " WHERE " + " + ".join(f"m{i}.machine_id" for i in range(9)) + " = 0"


@pytest.fixture
def readonly(mysql_test_conn):
    """Read-only settings for the test database, which holds exactly ROWS and one ETL run."""
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
        cur.execute(
            "INSERT INTO etl_runs (run_id, source_file, file_sha256, status, rows_read, rows_rejected, quality_report) "
            "VALUES (7, 'data/raw/ai4i2020.csv', %s, 'success', 5, 2, %s)",
            ("0" * 64, REPORT),
        )
        cur.executemany(
            "INSERT INTO sensor_readings (udi, machine_id, reading_ts, machine_failure, air_temp_k, quality_type, "
            "process_temp_k, rotational_speed_rpm, torque_nm, tool_wear_min, product_id, twf, hdf, pwf, osf, rnf, "
            "row_hash, etl_run_id) VALUES (%s, %s, %s, %s, %s, 'M', 308.6, 1500, 40.0, 0, 'M1', 0, 0, 0, 0, 0, %s, 7)",
            [(*row, "0" * 64) for row in ROWS],
        )
    return load_mysql_readonly_settings(test=True)


def test_rows_come_back_with_column_names_and_json_friendly_values(readonly):
    result = run_select(readonly, "SELECT udi, reading_ts, DATE(reading_ts) AS day, air_temp_k, machine_failure "
                                  "FROM sensor_readings WHERE udi <= 2 ORDER BY udi")

    assert result.columns == ["udi", "reading_ts", "day", "air_temp_k", "machine_failure"]
    assert result.rows == [
        [1, "2026-10-01 00:00:00", "2026-10-01", 298.1, 0],
        [2, "2026-10-01 00:01:00", "2026-10-01", 298.2, 1],
    ]
    assert result.row_count == 2
    assert result.truncated is False
    assert result.elapsed_ms >= 0


def test_aggregates_are_plain_numbers(readonly):
    # Machine 3: udi 2, 3, 5 -> 3 readings, 2 failures, rate 2/3.
    result = run_select(readonly, "SELECT COUNT(*) AS n, SUM(machine_failure) AS failures, "
                                  "ROUND(AVG(machine_failure), 4) AS rate FROM sensor_readings WHERE machine_id = 3")

    assert result.rows == [[3, 2, 0.6667]]
    assert [type(v) for v in result.rows[0]] == [int, int, float]


def test_json_values_are_parsed(readonly):
    result = run_select(readonly, "SELECT JSON_EXTRACT(quality_report, '$.warnings.failure_without_mode.count') AS fwm, "
                                  "quality_report->'$.warnings.mode_without_failure.by_mode' AS by_mode FROM etl_runs")

    assert result.rows == [[9, {"rnf": 18}]]


def test_more_rows_than_the_limit_are_cut_and_marked_truncated(readonly):
    result = run_select(readonly, "SELECT udi FROM sensor_readings ORDER BY udi", row_limit=3)

    assert result.rows == [[1], [2], [3]]
    assert result.row_count == 3
    assert result.truncated is True


def test_exactly_the_limit_is_not_truncated(readonly):
    result = run_select(readonly, "SELECT udi FROM sensor_readings ORDER BY udi", row_limit=5)

    assert result.row_count == 5
    assert result.truncated is False


def test_a_slow_query_is_stopped_by_the_server_after_the_time_limit(readonly):
    started = time.monotonic()
    with pytest.raises(QueryTimeoutError) as exc:
        run_select(readonly, SLOW_SQL, timeout_s=1)
    elapsed = time.monotonic() - started

    assert 0.9 <= elapsed < 3
    assert "1 second" in str(exc.value)


def test_a_mysql_error_comes_back_with_its_code_and_message(readonly):
    with pytest.raises(QueryFailedError) as exc:
        run_select(readonly, "SELECT no_such_column FROM machines")

    assert exc.value.code == 1054
    assert "no_such_column" in str(exc.value)


# --- defence in depth: bypass the guard, the database still refuses ------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO machines (machine_id, machine_name) VALUES (11, 'Machine 11')",
        "UPDATE machines SET machine_name = 'hacked' WHERE machine_id = 3",
        "DELETE FROM sensor_readings",
        "DROP TABLE sensor_readings",
        "TRUNCATE TABLE etl_runs",
        "CREATE TABLE scratch (a INT)",
        "ALTER TABLE machines ADD COLUMN x INT",
        "SELECT raw_line FROM etl_rejects",
        "SELECT user, authentication_string FROM mysql.user",
    ],
)
def test_the_readonly_account_is_refused_by_mysql_itself(readonly, mysql_test_conn, sql):
    with pytest.raises(QueryFailedError) as exc:
        run_select(readonly, sql)

    assert exc.value.code == 1142  # ER_TABLEACCESS_DENIED_ERROR: "... command denied to user"
    assert "denied" in str(exc.value)
    with mysql_test_conn.cursor() as cur:
        cur.execute("SELECT COUNT(*), MAX(machine_name) FROM machines")
        assert cur.fetchone() == (10, "Machine 10")
        cur.execute("SELECT COUNT(*) FROM sensor_readings")
        assert cur.fetchone() == (5,)


def test_the_readonly_account_cannot_grant_itself_more(readonly):
    with pytest.raises(QueryFailedError) as exc:
        run_select(readonly, f"GRANT INSERT ON `{readonly.database}`.* TO CURRENT_USER()")

    assert exc.value.code in (1044, 1045, 1227)  # access denied to database / privilege needed
