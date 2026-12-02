"""Spec for fetch_recent_readings (ticket 14): the newest readings of one machine, read with
the read-only account of query_sql.

Test data: machine 3 has udi 2, 3, 5 (in time order), machine 1 has udi 1.
"""

from datetime import datetime

import pytest

from common.config import MySQLSettings, load_mysql_readonly_settings
from mcp_server.machine_readings import ReadingsUnavailableError, fetch_recent_readings

pytestmark = pytest.mark.integration

ROWS = [  # udi, machine_id, reading_ts, torque_nm
    (1, 1, datetime(2026, 10, 1, 0, 0), 30.0),
    (2, 3, datetime(2026, 10, 1, 0, 1), 41.5),
    (3, 3, datetime(2026, 10, 1, 0, 2), 42.5),
    (5, 3, datetime(2026, 10, 2, 0, 1), 43.5),
]


@pytest.fixture
def readonly(mysql_test_conn):
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
        cur.execute("INSERT INTO etl_runs (run_id, source_file, file_sha256, status) "
                    "VALUES (7, 'data/raw/ai4i2020.csv', %s, 'success')", ("0" * 64,))
        cur.executemany(
            "INSERT INTO sensor_readings (udi, machine_id, reading_ts, torque_nm, machine_failure, air_temp_k, "
            "quality_type, process_temp_k, rotational_speed_rpm, tool_wear_min, product_id, twf, hdf, pwf, osf, rnf, "
            "row_hash, etl_run_id) VALUES (%s, %s, %s, %s, 0, 298.1, 'L', 308.6, 1500, 12, 'L1', 0, 0, 0, 0, 0, %s, 7)",
            [(*row, "0" * 64) for row in ROWS],
        )
    return load_mysql_readonly_settings(test=True)


def test_returns_the_newest_readings_of_the_machine_oldest_first(readonly):
    readings = fetch_recent_readings(readonly, 3, 2)

    assert [r.udi for r in readings] == [3, 5]
    assert readings[-1].reading_ts == "2026-10-02 00:01:00"
    assert readings[-1].reading == {"quality_type": "L", "air_temp_k": 298.1, "process_temp_k": 308.6,
                                    "rotational_speed_rpm": 1500, "torque_nm": 43.5, "tool_wear_min": 12}


def test_returns_fewer_readings_when_the_machine_has_fewer(readonly):
    assert [r.udi for r in fetch_recent_readings(readonly, 3, 50)] == [2, 3, 5]
    assert fetch_recent_readings(readonly, 9, 10) == []


def test_a_wrong_password_is_a_readable_error(readonly):
    wrong = MySQLSettings(readonly.host, readonly.port, readonly.user, "not-the-password", readonly.database)
    with pytest.raises(ReadingsUnavailableError, match="cannot read sensor_readings"):
        fetch_recent_readings(wrong, 3, 2)
