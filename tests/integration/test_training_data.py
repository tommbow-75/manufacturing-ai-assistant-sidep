"""Spec for reading the training data from MySQL (D17): what the model trains on, with the right types."""

import csv

import pytest

from common.config import load_mysql_settings
from common.db import connect
from etl.load import load_file
from ml.data import describe_source, load_training_data

pytestmark = pytest.mark.integration

HEADER = [
    "UDI", "Product ID", "Type", "Air temperature [K]", "Process temperature [K]",
    "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]",
    "Machine failure", "TWF", "HDF", "PWF", "OSF", "RNF",
]
# Real AI4I rows, written out of udi order on purpose. 78 is a TWF failure and
# 1438 a failure with no failure mode (D18 category 1).
ROWS = [
    ["78", "L47257", "L", "298.8", "308.9", "1455", "41.3", "208", "1", "1", "0", "0", "0", "0"],
    ["1", "M14860", "M", "298.1", "308.6", "1551", "42.8", "0", "0", "0", "0", "0", "0", "0"],
    ["1438", "H30851", "H", "298.8", "309.9", "1439", "45.2", "40", "1", "0", "0", "0", "0", "0"],
    ["2", "L47181", "L", "298.2", "308.7", "1408", "46.3", "3", "0", "0", "0", "0", "0", "0"],
]


@pytest.fixture
def loaded(mysql_test_conn, tmp_path):
    """The test database holding ROWS, loaded by the real ETL; returns (connection, etl run id)."""
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
    path = tmp_path / "ai4i.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(ROWS)
    summary = load_file(path, lambda: connect(load_mysql_settings(test=True)), report_dir=tmp_path / "reports")
    return mysql_test_conn, summary.run_id


def test_returns_key_raw_readings_and_label_ordered_by_udi(loaded):
    conn, _ = loaded

    df = load_training_data(conn)

    assert list(df.columns) == [
        "udi", "quality_type", "air_temp_k", "process_temp_k",
        "rotational_speed_rpm", "torque_nm", "tool_wear_min", "machine_failure",
    ]
    assert df["udi"].tolist() == [1, 2, 78, 1438]
    assert df.loc[0].tolist() == [1, "M", 298.1, 308.6, 1551, 42.8, 0, 0]
    assert df.loc[2].tolist() == [78, "L", 298.8, 308.9, 1455, 41.3, 208, 1]
    assert df["machine_failure"].tolist() == [0, 0, 1, 1]


def test_decimals_become_floats_and_booleans_become_ints(loaded):
    conn, _ = loaded

    dtypes = load_training_data(conn).dtypes.astype(str).to_dict()

    assert {c: dtypes[c] for c in ("air_temp_k", "process_temp_k", "torque_nm")} == dict.fromkeys(
        ("air_temp_k", "process_temp_k", "torque_nm"), "float64"
    )
    assert {c: dtypes[c] for c in ("udi", "rotational_speed_rpm", "tool_wear_min", "machine_failure")} == dict.fromkeys(
        ("udi", "rotational_speed_rpm", "tool_wear_min", "machine_failure"), "int64"
    )


def test_failure_modes_and_simulated_columns_are_not_read(loaded):
    conn, _ = loaded

    columns = set(load_training_data(conn).columns)

    assert not columns & {"twf", "hdf", "pwf", "osf", "rnf", "machine_id", "reading_ts", "product_id"}


def test_source_names_the_database_the_latest_etl_run_and_the_d18_rows(loaded):
    conn, run_id = loaded

    source = describe_source(conn)

    assert source == {
        "database": load_mysql_settings(test=True).database,
        "latest_success_etl_run_id": run_id,
        "failure_without_mode_rows": 1,  # udi 1438
    }


def test_empty_table_gives_an_empty_frame_with_the_same_columns(mysql_test_conn):
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")

    df = load_training_data(mysql_test_conn)

    assert len(df) == 0
    assert "machine_failure" in df.columns
