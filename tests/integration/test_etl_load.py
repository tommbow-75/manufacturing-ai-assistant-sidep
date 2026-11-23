"""Spec for the ETL entry point: give it a CSV path, get a run summary (D6, D9, D11)."""

import csv

import pytest

from etl.load import EtlInputError, load_file

pytestmark = pytest.mark.integration

HEADER = [
    "UDI", "Product ID", "Type", "Air temperature [K]", "Process temperature [K]",
    "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]",
    "Machine failure", "TWF", "HDF", "PWF", "OSF", "RNF",
]
# First rows of AI4I 2020, plus one failure row (udi 78 in the real file).
ROWS = [
    ["1", "M14860", "M", "298.1", "308.6", "1551", "42.8", "0", "0", "0", "0", "0", "0", "0"],
    ["2", "L47181", "L", "298.2", "308.7", "1408", "46.3", "3", "0", "0", "0", "0", "0", "0"],
    ["3", "L47182", "L", "298.1", "308.5", "1498", "49.4", "5", "0", "0", "0", "0", "0", "0"],
    ["4", "L47183", "L", "298.2", "308.6", "1433", "39.5", "7", "0", "0", "0", "0", "0", "0"],
    ["78", "L47257", "L", "298.8", "308.9", "1455", "41.3", "208", "1", "1", "0", "0", "0", "0"],
]


@pytest.fixture
def db(mysql_test_conn):
    """The test database, emptied of loaded data before each test (machines stay seeded)."""
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
    mysql_test_conn.commit()
    return mysql_test_conn


def write_csv(path, rows, encoding="utf-8"):
    with open(path, "w", newline="", encoding=encoding) as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def count_rows(conn, table):
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        return cur.fetchone()[0]


def test_first_load_inserts_every_row_and_records_a_successful_run(db, tmp_path):
    summary = load_file(write_csv(tmp_path / "ai4i.csv", ROWS), db)

    assert summary.status == "success"
    assert (summary.rows_read, summary.rows_inserted, summary.rows_updated, summary.rows_unchanged) == (5, 5, 0, 0)
    assert count_rows(db, "sensor_readings") == 5
    with db.cursor() as cur:
        cur.execute("SELECT status, rows_read, rows_inserted FROM etl_runs WHERE run_id = %s", (summary.run_id,))
        assert cur.fetchone() == ("success", 5, 5)


def test_rerunning_the_same_file_is_idempotent(db, tmp_path):
    path = write_csv(tmp_path / "ai4i.csv", ROWS)
    load_file(path, db)

    second = load_file(path, db)

    assert second.status == "success"
    assert (second.rows_inserted, second.rows_updated, second.rows_unchanged) == (0, 0, 5)
    assert count_rows(db, "sensor_readings") == 5


def test_changing_one_value_updates_only_that_row(db, tmp_path):
    load_file(write_csv(tmp_path / "v1.csv", ROWS), db)
    corrected = [row[:] for row in ROWS]
    corrected[1][6] = "46.9"  # udi 2: torque 46.3 -> 46.9

    summary = load_file(write_csv(tmp_path / "v2.csv", corrected), db)

    assert (summary.rows_inserted, summary.rows_updated, summary.rows_unchanged) == (0, 1, 4)
    with db.cursor() as cur:
        cur.execute("SELECT torque_nm, etl_run_id FROM sensor_readings WHERE udi = 2")
        torque, run_id = cur.fetchone()
    assert str(torque) == "46.9"
    assert run_id == summary.run_id


def test_bad_value_stops_the_run_with_the_csv_line_number_and_loads_nothing(db, tmp_path):
    broken = [row[:] for row in ROWS]
    broken[2][6] = "abc"  # udi 3 torque; header is line 1, so this row is line 4

    with pytest.raises(EtlInputError, match=r"line 4.*Torque \[Nm\]"):
        load_file(write_csv(tmp_path / "broken.csv", broken), db)

    assert count_rows(db, "sensor_readings") == 0


def test_loads_the_real_file_format_with_utf8_bom_and_crlf(db, tmp_path):
    # The UCI download starts with a UTF-8 BOM (EF BB BF) and uses CRLF line endings.
    path = write_csv(tmp_path / "ai4i_bom.csv", ROWS, encoding="utf-8-sig")
    assert path.read_bytes().startswith(b"\xef\xbb\xbfUDI")

    summary = load_file(path, db)

    assert (summary.rows_read, summary.rows_inserted) == (5, 5)


def test_missing_header_column_is_reported_as_a_header_problem(db, tmp_path):
    path = tmp_path / "wrong_header.csv"
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["ID"] + HEADER[1:])  # "UDI" renamed
        writer.writerows(ROWS)

    with pytest.raises(EtlInputError, match=r"line 1: missing column\(s\): UDI"):
        load_file(path, db)

    assert count_rows(db, "sensor_readings") == 0
