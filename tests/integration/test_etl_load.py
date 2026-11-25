"""Spec for the ETL entry point: give it a CSV path, get a run summary (D6, D7, D9, D11)."""

import csv
import os
import re
import time

import pytest

from common.config import load_mysql_settings
from common.db import connect
from etl.load import EtlInputError, EtlRunFailed, load_file, main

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
    """A connection for checking results, on the test database emptied of loaded data
    (machines stay seeded). Autocommit, so every query sees what the ETL committed."""
    mysql_test_conn.autocommit(True)
    with mysql_test_conn.cursor() as cur:
        for table in ("etl_rejects", "sensor_readings", "etl_runs"):
            cur.execute(f"DELETE FROM {table}")
    return mysql_test_conn


def connect_test():
    """What load_file asks for: a way to open a new connection to the test database."""
    return connect(load_mysql_settings(test=True))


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
    summary = load_file(write_csv(tmp_path / "ai4i.csv", ROWS), connect_test)

    assert summary.status == "success"
    assert (summary.rows_read, summary.rows_inserted, summary.rows_updated, summary.rows_unchanged) == (5, 5, 0, 0)
    assert count_rows(db, "sensor_readings") == 5
    with db.cursor() as cur:
        cur.execute("SELECT status, rows_read, rows_inserted FROM etl_runs WHERE run_id = %s", (summary.run_id,))
        assert cur.fetchone() == ("success", 5, 5)


def runs(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT run_id, status, rows_read, rows_inserted, rows_unchanged FROM etl_runs ORDER BY run_id")
        return list(cur.fetchall())


def test_rerunning_an_unchanged_file_is_skipped_without_reading_any_row(db, tmp_path):
    path = write_csv(tmp_path / "ai4i.csv", ROWS)
    first = load_file(path, connect_test)
    with db.cursor() as cur:
        cur.execute("DELETE FROM sensor_readings WHERE udi = 78")  # a change the file knows nothing about

    second = load_file(path, connect_test)

    assert second.status == "skipped"
    assert second.unchanged_since_run == first.run_id
    assert (second.rows_read, second.rows_inserted, second.rows_updated, second.rows_unchanged) == (0, 0, 0, 0)
    assert count_rows(db, "sensor_readings") == 4  # udi 78 not written back: no row was read
    assert runs(db) == [(first.run_id, "success", 5, 5, 0), (second.run_id, "skipped", 0, 0, 0)]
    with db.cursor() as cur:
        cur.execute("SELECT finished_at IS NOT NULL FROM etl_runs WHERE run_id = %s", (second.run_id,))
        assert cur.fetchone() == (1,)


def test_a_skipped_run_does_not_become_the_reference(db, tmp_path):
    path = write_csv(tmp_path / "ai4i.csv", ROWS)
    first = load_file(path, connect_test)
    load_file(path, connect_test)

    third = load_file(path, connect_test)

    assert third.status == "skipped"
    assert third.unchanged_since_run == first.run_id


def test_only_the_latest_successful_run_is_compared(db, tmp_path):
    v1 = write_csv(tmp_path / "v1.csv", ROWS)
    corrected = [row[:] for row in ROWS]
    corrected[1][6] = "46.9"  # udi 2: torque 46.3 -> 46.9
    load_file(v1, connect_test)
    load_file(write_csv(tmp_path / "v2.csv", corrected), connect_test)

    back_to_v1 = load_file(v1, connect_test)  # same hash as run 1, but run 2 changed the data since

    assert back_to_v1.status == "success"
    assert (back_to_v1.rows_inserted, back_to_v1.rows_updated, back_to_v1.rows_unchanged) == (0, 1, 4)


def test_force_reloads_an_unchanged_file(db, tmp_path):
    path = write_csv(tmp_path / "ai4i.csv", ROWS)
    load_file(path, connect_test)

    forced = load_file(path, connect_test, force=True)

    assert forced.status == "success"
    assert forced.unchanged_since_run is None
    assert (forced.rows_read, forced.rows_inserted, forced.rows_updated, forced.rows_unchanged) == (5, 0, 0, 5)
    assert count_rows(db, "sensor_readings") == 5


def test_changing_one_value_updates_only_that_row(db, tmp_path):
    load_file(write_csv(tmp_path / "v1.csv", ROWS), connect_test)
    corrected = [row[:] for row in ROWS]
    corrected[1][6] = "46.9"  # udi 2: torque 46.3 -> 46.9

    summary = load_file(write_csv(tmp_path / "v2.csv", corrected), connect_test)

    assert (summary.rows_inserted, summary.rows_updated, summary.rows_unchanged) == (0, 1, 4)
    with db.cursor() as cur:
        cur.execute("SELECT torque_nm, etl_run_id FROM sensor_readings WHERE udi = 2")
        torque, run_id = cur.fetchone()
    assert str(torque) == "46.9"
    assert run_id == summary.run_id


# About ten lines with deliberately broken rows mixed in (D11). Real AI4I rows; the
# broken ones are copies with one value damaged. CSV line numbers: header = 1.
DIRTY_ROWS = [
    ["1", "M14860", "M", "298.1", "308.6", "1551", "42.8", "0", "0", "0", "0", "0", "0", "0"],    # 2 ok
    ["2", "L47181", "L", "298.2", "308.7", "1408", "46.3", "3", "0", "0", "0", "0", "0", "0"],    # 3 ok
    ["3", "L47182", "L", "298.1", "308.5", "1498", "abc", "5", "0", "0", "0", "0", "0", "0"],     # 4 type
    ["4", "L47183", "L", "298.2", "308.6", "1433", "39.5", "7", "0", "0", "0", "0", "0", "0"],    # 5 ok
    ["5", "L47184", "X", "298.2", "308.7", "1408", "40.0", "9", "0", "0", "0", "0", "0", "0"],    # 6 Type
    ["6", "M14865", "M", "", "308.6", "1425", "41.9", "11", "0", "0", "0", "0", "0", "0"],        # 7 missing
    ["2", "L47181", "L", "298.2", "308.7", "1408", "47.0", "3", "0", "0", "0", "0", "0", "0"],    # 8 duplicate
    ["7", "L47186", "L", "298.1", "308.6", "1558", "999", "14", "0", "0", "0", "0", "0", "0"],    # 9 range
    ["78", "L47257", "L", "298.8", "308.9", "1455", "41.3", "208", "1", "1", "0", "0", "0", "0"], # 10 ok
    ["8", "L47187", "L", "298.1", "308.6", "1527", "40.2", "16", "0", "0", "0", "0", "0", "0"],   # 11 ok
]
GOOD_UDIS = [1, 2, 4, 8, 78]
EXPECTED_REJECTS = [
    (4, "Torque [Nm]: not a decimal number: 'abc'"),
    (6, "Type: must be L, M or H, got 'X'"),
    (7, "Air temperature [K]: missing value"),
    (8, "UDI: duplicate of line 3"),
    (9, "Torque [Nm]: out of range 0.0 to 200.0: '999'"),
]


def rejects(conn, run_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT line_no, reason, raw_line FROM etl_rejects WHERE run_id = %s ORDER BY line_no", (run_id,)
        )
        return cur.fetchall()


def test_bad_rows_are_rejected_with_line_number_and_reason_and_the_rest_are_loaded(db, tmp_path):
    summary = load_file(write_csv(tmp_path / "dirty.csv", DIRTY_ROWS), connect_test)

    assert summary.status == "success"
    assert (summary.rows_read, summary.rows_inserted, summary.rows_rejected) == (10, 5, 5)
    assert [(line, reason) for line, reason, _ in rejects(db, summary.run_id)] == EXPECTED_REJECTS
    with db.cursor() as cur:
        cur.execute("SELECT udi FROM sensor_readings ORDER BY udi")
        assert [udi for (udi,) in cur.fetchall()] == GOOD_UDIS
        cur.execute("SELECT torque_nm FROM sensor_readings WHERE udi = 2")
        assert str(cur.fetchone()[0]) == "46.3"  # the first udi 2 is kept, the duplicate is not
        cur.execute("SELECT rows_read, rows_inserted, rows_rejected FROM etl_runs WHERE run_id = %s", (summary.run_id,))
        assert cur.fetchone() == (10, 5, 5)


def test_rejected_row_keeps_the_original_line_text(db, tmp_path):
    summary = load_file(write_csv(tmp_path / "dirty.csv", DIRTY_ROWS), connect_test)

    raw_by_line = {line: raw for line, _, raw in rejects(db, summary.run_id)}
    assert raw_by_line[6] == "5,L47184,X,298.2,308.7,1408,40.0,9,0,0,0,0,0,0"
    assert raw_by_line[7] == "6,M14865,M,,308.6,1425,41.9,11,0,0,0,0,0,0"


def test_clean_file_reports_zero_rejected(db, tmp_path):
    summary = load_file(write_csv(tmp_path / "ai4i.csv", ROWS), connect_test)

    assert summary.rows_rejected == 0
    assert count_rows(db, "etl_rejects") == 0


def test_rejected_rows_do_not_change_the_simulated_columns_of_other_rows(db, tmp_path):
    clean = [row for i, row in enumerate(DIRTY_ROWS) if i in (0, 1, 3, 8, 9)]
    load_file(write_csv(tmp_path / "clean.csv", clean), connect_test)
    expected = simulated_columns(db)
    with db.cursor() as cur:
        cur.execute("DELETE FROM sensor_readings")

    load_file(write_csv(tmp_path / "dirty.csv", DIRTY_ROWS), connect_test)

    assert sorted(expected) == GOOD_UDIS
    assert simulated_columns(db) == expected


def simulated_columns(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT udi, machine_id, reading_ts FROM sensor_readings")
        return {udi: (machine, ts) for udi, machine, ts in cur.fetchall()}


def test_line_numbers_count_physical_lines_and_bad_row_shapes_are_rejected(db, tmp_path):
    path = tmp_path / "shapes.csv"
    good = ",".join(ROWS[0])
    path.write_text(
        ",".join(HEADER) + "\n"
        + good + "\n"                                   # line 2 ok
        + "\n"                                          # line 3 blank, skipped
        + "2,L47181,L,298.2,308.7,1408,46.3,3,0,0\n"   # line 4 short row
        + ",".join(ROWS[2]) + ",7\n"                    # line 5 one value too many
        + ",".join(ROWS[3]) + "\n",                     # line 6 ok
        encoding="utf-8",
    )

    summary = load_file(path, connect_test)

    assert (summary.rows_read, summary.rows_inserted, summary.rows_rejected) == (4, 2, 2)
    assert [(line, reason) for line, reason, _ in rejects(db, summary.run_id)] == [
        (4, "HDF: missing value; PWF: missing value; OSF: missing value; RNF: missing value"),
        (5, "row has 1 value(s) more than the header"),
    ]


def test_reason_longer_than_the_column_is_cut_to_fit(db, tmp_path):
    # Every field empty: 14 reasons, well over etl_rejects.reason VARCHAR(255).
    summary = load_file(write_csv(tmp_path / "empty_row.csv", [[""] * len(HEADER), ROWS[0]]), connect_test)

    assert (summary.rows_inserted, summary.rows_rejected) == (1, 1)
    [(line, reason, raw)] = rejects(db, summary.run_id)
    assert line == 2
    assert raw == "," * (len(HEADER) - 1)
    assert len(reason) == 255
    assert reason.startswith("UDI: missing value; Product ID: missing value; Type: missing value; ")
    assert reason.endswith("...")


def test_loads_the_real_file_format_with_utf8_bom_and_crlf(db, tmp_path):
    # The UCI download starts with a UTF-8 BOM (EF BB BF) and uses CRLF line endings.
    path = write_csv(tmp_path / "ai4i_bom.csv", ROWS, encoding="utf-8-sig")
    assert path.read_bytes().startswith(b"\xef\xbb\xbfUDI")

    summary = load_file(path, connect_test)

    assert (summary.rows_read, summary.rows_inserted) == (5, 5)


def test_missing_header_column_is_reported_as_a_header_problem(db, tmp_path):
    path = tmp_path / "wrong_header.csv"
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["ID"] + HEADER[1:])  # "UDI" renamed
        writer.writerows(ROWS)

    with pytest.raises(EtlRunFailed, match=r"line 1: missing column\(s\): UDI") as caught:
        load_file(path, connect_test)

    assert isinstance(caught.value.__cause__, EtlInputError)
    assert count_rows(db, "sensor_readings") == 0
    assert failed_run(db, caught.value.run_id)[0] == "failed"


# --- one transaction per file (D9): a failure part-way leaves no trace in the data ---

@pytest.fixture
def db_refuses_udi_6(db):
    """Make MySQL itself refuse to store udi 6, so a load fails part-way through.

    A real database error, not a mock: the ETL's own validation lets the row pass,
    then the INSERT is refused by a CHECK constraint. (A trigger with SIGNAL would do
    the same, but creating one needs SUPER while binary logging is on.) Call the
    returned function to lift the constraint early; it is dropped after the test anyway.
    """
    with db.cursor() as cur:
        cur.execute("ALTER TABLE sensor_readings ADD CONSTRAINT chk_test_refuse_udi_6 CHECK (udi <> 6)")
    lifted = False

    def lift():
        nonlocal lifted
        if not lifted:
            with db.cursor() as cur:
                cur.execute("ALTER TABLE sensor_readings DROP CHECK chk_test_refuse_udi_6")
            lifted = True

    yield lift
    lift()


# Valid rows and rejected rows first, then udi 6 (refused by the database), then more.
# Compared with ROWS: udi 1 has a new torque, udi 5 is new.
ROWS_FAILING_AT_UDI_6 = [
    ["1", "M14860", "M", "298.1", "308.6", "1551", "43.0", "0", "0", "0", "0", "0", "0", "0"],   # 2 update
    ["2", "L47181", "L", "298.2", "308.7", "1408", "46.3", "3", "0", "0", "0", "0", "0", "0"],   # 3 unchanged
    ["3", "L47182", "L", "298.1", "308.5", "1498", "abc", "5", "0", "0", "0", "0", "0", "0"],    # 4 reject
    ["5", "L47184", "L", "298.2", "308.7", "1408", "40.0", "9", "0", "0", "0", "0", "0", "0"],   # 5 insert
    ["9", "L47188", "X", "298.1", "308.6", "1527", "40.2", "16", "0", "0", "0", "0", "0", "0"],  # 6 reject
    ["6", "M14865", "M", "298.1", "308.6", "1425", "41.9", "11", "0", "0", "0", "0", "0", "0"],  # 7 refused
    ["7", "L47186", "L", "298.1", "308.6", "1558", "42.4", "14", "0", "0", "0", "0", "0", "0"],  # 8 never reached
]


def table_contents(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT udi, torque_nm, row_hash, etl_run_id, updated_at FROM sensor_readings ORDER BY udi")
        readings = cur.fetchall()
        cur.execute("SELECT * FROM etl_rejects ORDER BY reject_id")
        return readings, cur.fetchall()


def failed_run(conn, run_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT status, error_message, finished_at IS NOT NULL, rows_read, rows_inserted, rows_rejected "
            "FROM etl_runs WHERE run_id = %s",
            (run_id,),
        )
        return cur.fetchone()


def test_a_failure_part_way_undoes_every_write_of_that_run(db, db_refuses_udi_6, tmp_path):
    load_file(write_csv(tmp_path / "v1.csv", ROWS), connect_test)
    load_file(write_csv(tmp_path / "dirty.csv", DIRTY_ROWS[2:3]), connect_test)  # one earlier reject
    before = table_contents(db)
    assert len(before[0]) == 5 and len(before[1]) == 1

    with pytest.raises(EtlRunFailed, match="chk_test_refuse_udi_6"):
        load_file(write_csv(tmp_path / "v2.csv", ROWS_FAILING_AT_UDI_6), connect_test)

    # The update of udi 1, the insert of udi 5 and the two rejects were all undone.
    assert table_contents(db) == before


def test_a_failed_run_is_logged_with_its_error_message(db, db_refuses_udi_6, tmp_path):
    started = time.monotonic()
    with pytest.raises(EtlRunFailed) as caught:
        load_file(write_csv(tmp_path / "v2.csv", ROWS_FAILING_AT_UDI_6), connect_test)
    # Logging 'failed' must not wait for a lock held by the data transaction
    # (innodb_lock_wait_timeout is 50 s by default).
    assert time.monotonic() - started < 10

    status, error_message, finished, *counts = failed_run(db, caught.value.run_id)
    assert (status, finished) == ("failed", 1)
    assert "Check constraint 'chk_test_refuse_udi_6' is violated" in error_message
    assert error_message == caught.value.reason
    assert counts == [0, 0, 0]  # nothing of this run is in the data, so nothing is counted
    assert count_rows(db, "sensor_readings") == 0 and count_rows(db, "etl_rejects") == 0


def test_a_failed_run_is_not_a_reference_for_skipping(db, db_refuses_udi_6, tmp_path):
    path = write_csv(tmp_path / "v2.csv", ROWS_FAILING_AT_UDI_6)
    with pytest.raises(EtlRunFailed):
        load_file(path, connect_test)
    db_refuses_udi_6()  # the cause is fixed

    retry = load_file(path, connect_test)

    assert retry.status == "success"
    assert (retry.rows_inserted, retry.rows_rejected) == (5, 2)


@pytest.fixture
def cli_on_test_db(monkeypatch):
    """The CLI reads MYSQL_DATABASE; point it at the test database for this test only."""
    monkeypatch.setenv("MYSQL_DATABASE", os.environ["MYSQL_TEST_DATABASE"])


def test_cli_summary_line_shows_the_rejected_count(db, cli_on_test_db, tmp_path, capsys):
    exit_code = main([str(write_csv(tmp_path / "dirty.csv", DIRTY_ROWS))])

    assert exit_code == 0
    assert re.fullmatch(
        r"run \d+: success \| read 10 \| inserted 5 \| updated 0 \| unchanged 0 \| rejected 5\n",
        capsys.readouterr().out,
    )


def test_cli_says_when_and_why_a_run_was_skipped(db, cli_on_test_db, tmp_path, capsys):
    path = str(write_csv(tmp_path / "ai4i.csv", ROWS))
    main([path])
    first_run = re.match(r"run (\d+): success", capsys.readouterr().out).group(1)

    exit_code = main([path])

    assert exit_code == 0
    assert re.fullmatch(
        rf"run \d+: skipped \| file unchanged since run {first_run} \(use --force to reload\)\n",
        capsys.readouterr().out,
    )


def test_cli_force_reloads_the_file(db, cli_on_test_db, tmp_path, capsys):
    path = str(write_csv(tmp_path / "ai4i.csv", ROWS))
    main([path])
    capsys.readouterr()

    exit_code = main([path, "--force"])

    assert exit_code == 0
    assert re.fullmatch(
        r"run \d+: success \| read 5 \| inserted 0 \| updated 0 \| unchanged 5 \| rejected 0\n",
        capsys.readouterr().out,
    )


def test_cli_reports_a_failed_run_and_exits_non_zero(db, cli_on_test_db, tmp_path, capsys):
    path = tmp_path / "wrong_header.csv"
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows([["ID"] + HEADER[1:], ROWS[0]])

    exit_code = main([str(path)])

    assert exit_code == 1
    out = capsys.readouterr().out
    assert re.fullmatch(r"run \d+: failed \| line 1: missing column\(s\): UDI \(nothing was written\)\n", out)
