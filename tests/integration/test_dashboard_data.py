"""Spec for what the dashboard reads from MySQL (D22): the latest reading of each machine,
failure rates per machine and time bucket, and the power series of the SPC chart.

The readings below are written straight into the test database (machine_id and reading_ts
are chosen here, not simulated by the ETL); every expected value is counted by hand:

    udi  machine  reading_ts          failure  torque  rpm
    1    1        2026-10-01 01:00    0        40.0    1500   power 2000*pi  = 6283.185
    2    1        2026-10-01 13:00    1        60.0    1000   power 2000*pi  = 6283.185
    3    1        2026-10-02 05:00    0        30.0    1200   power 1200*pi  = 3769.911
    4    3        2026-10-01 02:00    0        50.0    1800   power 3000*pi  = 9424.778
    5    3        2026-10-02 06:00    1        20.0    1500   power 1000*pi  = 3141.593
    6    3        2026-10-02 23:59    1        45.0    1400   power 2100*pi  = 6597.345
    7    2        2026-10-02 10:00    0        35.0    1600
    8    2        2026-10-02 10:00    0        36.0    1600   same time as udi 7: the higher udi is newer

    per day           machine 1    machine 2    machine 3
    2026-10-01        2 / 1        -            1 / 0
    2026-10-02        1 / 0        2 / 0        2 / 2
"""

from datetime import datetime

import pytest

from common.config import load_mysql_settings
from dashboard.data import failure_rate_trend, latest_readings, power_series

pytestmark = pytest.mark.integration

#        udi machine ts                          fail quality air    process rpm  torque wear
ROWS = [
    (1, 1, datetime(2026, 10, 1, 1, 0), 0, "M", 298.1, 308.6, 1500, 40.0, 0),
    (2, 1, datetime(2026, 10, 1, 13, 0), 1, "L", 298.2, 308.7, 1000, 60.0, 210),
    (3, 1, datetime(2026, 10, 2, 5, 0), 0, "H", 298.3, 308.8, 1200, 30.0, 15),
    (4, 3, datetime(2026, 10, 1, 2, 0), 0, "M", 299.0, 309.0, 1800, 50.0, 30),
    (5, 3, datetime(2026, 10, 2, 6, 0), 1, "L", 302.5, 310.9, 1500, 20.0, 100),
    (6, 3, datetime(2026, 10, 2, 23, 59), 1, "L", 300.4, 310.1, 1400, 45.0, 220),
    (7, 2, datetime(2026, 10, 2, 10, 0), 0, "M", 297.0, 307.5, 1600, 35.0, 50),
    (8, 2, datetime(2026, 10, 2, 10, 0), 0, "M", 297.1, 307.6, 1600, 36.0, 51),
]


@pytest.fixture
def db(mysql_test_conn):
    """Test database settings, with exactly ROWS in sensor_readings."""
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
        cur.execute("INSERT INTO etl_runs (source_file, file_sha256, status) VALUES ('test', %s, 'success')",
                    ("0" * 64,))
        run_id = cur.lastrowid
        cur.executemany(
            "INSERT INTO sensor_readings (udi, machine_id, reading_ts, machine_failure, quality_type, air_temp_k, "
            "process_temp_k, rotational_speed_rpm, torque_nm, tool_wear_min, product_id, twf, hdf, pwf, osf, rnf, "
            "row_hash, etl_run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'T0', 0, 0, 0, 0, 0, %s, %s)",
            [(*row, "0" * 64, run_id) for row in ROWS],
        )
    return load_mysql_settings(test=True)


def test_latest_readings_are_one_row_per_machine_with_the_raw_columns_the_api_takes(db):
    result = latest_readings(db)

    assert result.ok, result.error
    df = result.data
    assert list(df.columns) == [
        "machine_id", "udi", "reading_ts", "quality_type", "air_temp_k", "process_temp_k",
        "rotational_speed_rpm", "torque_nm", "tool_wear_min",
    ]
    assert df["machine_id"].tolist() == [1, 2, 3]
    assert df["udi"].tolist() == [3, 8, 6]  # machine 2: same time, higher udi wins
    assert df.iloc[2].tolist() == [3, 6, datetime(2026, 10, 2, 23, 59), "L", 300.4, 310.1, 1400, 45.0, 220]
    # DECIMAL columns come back as plain floats, ready for JSON
    assert all(type(v) is float for v in df["air_temp_k"].tolist() + df["torque_nm"].tolist())


def test_failure_rate_trend_counts_readings_and_failures_per_machine_and_day(db):
    result = failure_rate_trend(db)

    assert result.ok, result.error
    rows = [tuple(r) for r in result.data[["bucket_start", "machine_id", "readings", "failures"]].itertuples(index=False)]
    assert rows == [
        (datetime(2026, 10, 1), 1, 2, 1),
        (datetime(2026, 10, 1), 3, 1, 0),
        (datetime(2026, 10, 2), 1, 1, 0),
        (datetime(2026, 10, 2), 2, 2, 0),
        (datetime(2026, 10, 2), 3, 2, 2),
    ]
    assert result.data["failure_rate"].tolist() == pytest.approx([0.5, 0.0, 0.0, 0.0, 1.0])


def test_failure_rate_trend_can_use_twelve_hour_buckets(db):
    result = failure_rate_trend(db, bucket_hours=12)

    rows = [tuple(r) for r in result.data[["bucket_start", "machine_id", "readings", "failures"]].itertuples(index=False)]
    assert rows == [
        (datetime(2026, 10, 1, 0), 1, 1, 0),
        (datetime(2026, 10, 1, 0), 3, 1, 0),
        (datetime(2026, 10, 1, 12), 1, 1, 1),
        (datetime(2026, 10, 2, 0), 1, 1, 0),
        (datetime(2026, 10, 2, 0), 2, 2, 0),
        (datetime(2026, 10, 2, 0), 3, 1, 1),
        (datetime(2026, 10, 2, 12), 3, 1, 1),
    ]


def test_power_series_of_one_machine_is_in_time_order_with_power_in_watts(db):
    result = power_series(db, machine_id=3)

    assert result.ok, result.error
    df = result.data
    assert df["udi"].tolist() == [4, 5, 6]
    assert df["reading_ts"].tolist() == [datetime(2026, 10, 1, 2), datetime(2026, 10, 2, 6), datetime(2026, 10, 2, 23, 59)]
    assert df["power_w"].tolist() == pytest.approx([9424.778, 3141.593, 6597.345], abs=1e-3)


def test_power_series_of_all_machines(db):
    df = power_series(db).data

    assert df["udi"].tolist() == [1, 4, 2, 3, 5, 7, 8, 6]  # by reading_ts, then udi
    assert df["machine_id"].tolist() == [1, 3, 1, 1, 3, 2, 2, 3]
    assert df["power_w"].iloc[0] == pytest.approx(6283.185, abs=1e-3)
