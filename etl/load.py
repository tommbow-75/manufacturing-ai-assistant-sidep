"""ETL entry point: load an AI4I CSV into MySQL and return a run summary.

    python -m etl.load data/raw/ai4i2020.csv [--force] [--report-dir DIR]

The public interface is one call, load_file(path, connect, *, force=False,
report_dir=...) -> RunSummary, where `connect` opens a new database connection.
Everything else stays behind it:
- Incremental skip (D6): a file identical to the one of the latest successful run is
  not read at all; the run is logged as 'skipped'.
- Validation (D7): rows that break an error-level rule (etl/validate.py) go to
  etl_rejects with their line number, original text and reason; the others load.
- One transaction per file (D9): the rows, the rejects and the run's 'success' mark
  are committed together or not at all. The run log is written on a second,
  autocommit connection, so a failed run is still recorded ('failed' + error_message)
  after its data was rolled back; the error then surfaces as EtlRunFailed.
- Quality report (D7, D10): every row that passed validation also goes through
  etl/quality.py. The report is stored in etl_runs.quality_report in the same
  transaction, returned on the summary, and saved as a JSON file after the commit.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from pymysql.connections import Connection

from etl.quality import QualityReport, format_summary
from etl.simulate import simulate_fields
from etl.validate import CSV_COLUMNS, RowValidator

# Everything written to sensor_readings and covered by row_hash (docs/schema.md section 5).
DATA_COLUMNS = list(CSV_COLUMNS.values()) + ["machine_id", "reading_ts"]
REASON_MAX_LENGTH = 255  # etl_rejects.reason VARCHAR(255)
# Where the report file goes, relative to the folder the ETL runs from (the project root).
DEFAULT_REPORT_DIR = Path("reports") / "quality"


class EtlInputError(ValueError):
    """The file as a whole cannot be loaded (e.g. a missing header column).

    Problems in a single row are not this error: they become rejects (D7).
    """


class EtlRunFailed(RuntimeError):
    """A run started but did not finish: none of its writes stayed in the database.

    The run is logged in etl_runs as 'failed' with `reason` as its error_message.
    The original exception is chained as __cause__.
    """

    def __init__(self, run_id: int, reason: str):
        super().__init__(reason)
        self.run_id = run_id
        self.reason = reason


@dataclass(frozen=True)
class RunSummary:
    run_id: int
    status: str
    rows_read: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int
    rows_rejected: int
    unchanged_since_run: int | None = None  # set when skipped: the run that loaded this same file
    # Success only. The same dict is in etl_runs.quality_report and in the file at report_path.
    quality_report: dict | None = None
    report_path: Path | None = None        # None when skipped, or when the file could not be written
    report_file_error: str | None = None   # why the file could not be written (the run still succeeded)


def load_file(
    path: str | Path,
    connect: Callable[[], Connection],
    *,
    force: bool = False,
    report_dir: str | Path = DEFAULT_REPORT_DIR,
) -> RunSummary:
    """Load one AI4I CSV file and return what happened.

    `connect` opens a new connection to the target database (no arguments). load_file
    opens two and closes both: one carries the data transaction, the other writes the
    run log (etl_runs) on its own, so the log survives a rollback of the data (D9).

    When the file's SHA-256 equals that of the latest successful run, nothing has
    changed since: no row is read and the run is recorded as 'skipped' (D6).
    force=True loads the file anyway.

    A successful run also returns its quality report and saves it as
    <report_dir>/run_<run_id>.json. The file is written after the commit: if that
    fails, the run stays a success (the report is in etl_runs) and report_file_error
    says why.
    """
    path = Path(path)
    file_sha256 = _file_sha256(path)
    run_log = connect()
    try:
        run_log.autocommit(True)
        last_success = _latest_success(run_log)
        if not force and last_success and last_success[1] == file_sha256:
            return _record_skip(run_log, path, file_sha256, unchanged_since_run=last_success[0])
        run_id = _start_run(run_log, path, file_sha256)
        try:
            summary = _load_in_one_transaction(connect, path, run_id, file_sha256)
        except Exception as exc:
            # The data transaction is already rolled back and its connection closed,
            # so it holds no lock on this etl_runs row any more (see _record_failure).
            reason = _describe(exc)
            _record_failure(run_log, run_id, reason)
            raise EtlRunFailed(run_id, reason) from exc
    finally:
        run_log.close()
    return _save_report_file(summary, Path(report_dir))


def _save_report_file(summary: RunSummary, report_dir: Path) -> RunSummary:
    """Write the committed report to <report_dir>/run_<run_id>.json.

    Runs after the commit on purpose. The database is the record; the file is a copy
    for reading. Failing the run because of the copy would mean undoing data that is
    already committed, so a write error is reported on the summary instead. The file
    is written under a temporary name and then renamed, so a half-written report
    never sits under the final name.
    """
    target = report_dir / f"run_{summary.run_id}.json"
    temporary = target.with_name(target.name + ".tmp")
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(summary.quality_report, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
    except OSError as exc:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        return replace(summary, report_file_error=f"{type(exc).__name__}: {exc}")
    return replace(summary, report_path=target)


def _load_in_one_transaction(
    connect: Callable[[], Connection], path: Path, run_id: int, file_sha256: str
) -> RunSummary:
    """Write every row of the file and the run's 'success' mark as one transaction (D9).

    Either all of it is committed (sensor_readings, etl_rejects and the etl_runs row
    turning 'success', with its quality report) or none of it: there is no moment
    where the data is in but the run still reads 'running'. On any error the transaction is rolled back before the
    error leaves this function.
    """
    conn = connect()
    try:
        conn.autocommit(False)
        counts = {"inserted": 0, "updated": 0, "unchanged": 0}
        rows_read = rows_rejected = 0
        validator = RowValidator()
        quality = QualityReport()
        with conn.cursor() as cur:
            for line_no, raw_line, raw in _read_rows(path):
                rows_read += 1
                result = validator.check(raw, line_no)
                if not result.ok:
                    rows_rejected += 1
                    cur.execute(_REJECT_SQL, (run_id, line_no, raw_line, _reason(result.errors)))
                    continue
                record = _with_simulated_fields(result.values)
                quality.add(record)  # only looks: warnings never stop or change a row (D7)
                affected = cur.execute(_UPSERT_SQL, [record[c] for c in DATA_COLUMNS] + [_row_hash(record), run_id])
                counts[_AFFECTED_ROWS_MEANING[affected]] += 1
        report = quality.to_dict(
            run_id=run_id, source_file=str(path), file_sha256=file_sha256,
            rows_read=rows_read, rows_rejected=rows_rejected, generated_at=datetime.now().astimezone(),
        )
        summary = RunSummary(
            run_id, "success", rows_read, counts["inserted"], counts["updated"], counts["unchanged"], rows_rejected,
            quality_report=report,
        )
        _mark_success(conn, summary)
        conn.commit()
        return summary
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _describe(exc: Exception) -> str:
    """The error_message for a failed run: our own input errors speak for themselves."""
    return str(exc) if isinstance(exc, EtlInputError) else f"{type(exc).__name__}: {exc}"


def _read_rows(path: Path):
    """Yield (line number of the row's first line, its original text, {header: value}).

    The header is line 1. Blank lines are skipped but still counted, so the number
    always matches what an editor shows. The row dict follows csv.DictReader's
    convention: None for fields missing from a short row, extras under the key None.
    """
    # utf-8-sig: the UCI download starts with a UTF-8 BOM, which plain utf-8 would
    # glue onto the first header ("\ufeffUDI"). A file without a BOM reads the same.
    with open(path, newline="", encoding="utf-8-sig") as f:
        lines = _LineRecorder(f)
        reader = csv.reader(lines)
        header = next(reader, [])
        lines.take()  # the header line
        missing = [name for name in CSV_COLUMNS if name not in header]
        if missing:
            raise EtlInputError(f"line 1: missing column(s): {', '.join(missing)}")
        for fields in reader:
            line_no, raw_line = lines.take()
            if not fields:
                continue  # blank line
            row = dict(zip(header, fields))
            row.update({name: None for name in header[len(fields):]})
            if len(fields) > len(header):
                row[None] = fields[len(header):]
            yield line_no, raw_line, row


class _LineRecorder:
    """Feeds csv.reader line by line and remembers the text of the current record.

    csv.reader only returns parsed fields; etl_rejects needs the line as it was in
    the file. A quoted field may span lines, so a record can be several lines.
    """

    def __init__(self, f):
        self._f = f
        self._pending: list[str] = []
        self._lines_taken = 0

    def __iter__(self):
        return self

    def __next__(self) -> str:
        line = next(self._f)
        self._pending.append(line)
        return line

    def take(self) -> tuple[int, str]:
        """(line number where the record just read starts, its text without the newline)."""
        line_no = self._lines_taken + 1
        self._lines_taken += len(self._pending)
        text = "".join(self._pending).rstrip("\r\n")
        self._pending.clear()
        return line_no, text


def _with_simulated_fields(values: dict) -> dict:
    simulated = simulate_fields(values["udi"], values["machine_failure"])
    return {**values, "machine_id": simulated.machine_id, "reading_ts": simulated.reading_ts}


def _reason(errors: tuple[str, ...]) -> str:
    """All reasons in one line, cut to fit etl_rejects.reason (raw_line keeps the full row)."""
    text = "; ".join(errors)
    if len(text) > REASON_MAX_LENGTH:
        text = text[: REASON_MAX_LENGTH - 3] + "..."
    return text


def _row_hash(record: dict) -> str:
    """SHA-256 fingerprint of the row's content, in a fixed column order."""
    parts = []
    for column in DATA_COLUMNS:
        value = record[column]
        if isinstance(value, bool):
            parts.append("1" if value else "0")
        elif hasattr(value, "isoformat"):
            parts.append(value.isoformat())
        else:
            parts.append(str(value))
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _latest_success(run_log) -> tuple[int, str] | None:
    """(run_id, file_sha256) of the latest successful run, or None.

    Only the latest one counts: if an older success had the same file but a later run
    loaded something else, the database no longer matches that file.
    """
    with run_log.cursor() as cur:
        cur.execute("SELECT run_id, file_sha256 FROM etl_runs WHERE status = 'success' ORDER BY run_id DESC LIMIT 1")
        return cur.fetchone()


def _record_skip(run_log, path: Path, file_sha256: str, *, unchanged_since_run: int) -> RunSummary:
    with run_log.cursor() as cur:
        cur.execute(
            "INSERT INTO etl_runs (source_file, file_sha256, status, finished_at) VALUES (%s, %s, 'skipped', NOW())",
            (str(path), file_sha256),
        )
        run_id = cur.lastrowid
    return RunSummary(run_id, "skipped", 0, 0, 0, 0, 0, unchanged_since_run=unchanged_since_run)


def _start_run(run_log, path: Path, file_sha256: str) -> int:
    with run_log.cursor() as cur:
        cur.execute(
            "INSERT INTO etl_runs (source_file, file_sha256, status) VALUES (%s, %s, 'running')",
            (str(path), file_sha256),
        )
        return cur.lastrowid


def _record_failure(run_log, run_id: int, reason: str) -> None:
    """Mark the run 'failed', on the run-log connection.

    Must run only after the data transaction has ended: inserting into sensor_readings
    and etl_rejects puts a shared lock on this etl_runs row (their foreign keys point to
    it), and this UPDATE would wait for that lock until innodb_lock_wait_timeout.
    `status = 'running'` guards the one ambiguous case, a COMMIT whose reply was lost:
    if it did reach the server, the run is 'success' and must stay so.
    """
    with run_log.cursor() as cur:
        cur.execute(
            "UPDATE etl_runs SET status = 'failed', finished_at = NOW(), error_message = %s "
            "WHERE run_id = %s AND status = 'running'",
            (reason, run_id),
        )


def _mark_success(conn, s: RunSummary) -> None:
    """Turn the run 'success', inside the data transaction, so it commits with the data.

    The run-log connection never touches this row while the transaction is open, so
    the exclusive lock this UPDATE takes conflicts with nothing.
    """
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE etl_runs
               SET status = 'success', finished_at = NOW(), rows_read = %s,
                   rows_inserted = %s, rows_updated = %s, rows_unchanged = %s, rows_rejected = %s,
                   quality_report = %s
               WHERE run_id = %s""",
            (
                s.rows_read, s.rows_inserted, s.rows_updated, s.rows_unchanged, s.rows_rejected,
                json.dumps(s.quality_report), s.run_id,
            ),
        )


# Idempotent write keyed on udi (docs/schema.md section 5). Each column is only replaced
# when the fingerprint changed, and row_hash must be assigned LAST: MySQL applies the
# assignments left to right, so updating it first would make every IF() see "no change".
_UPDATE_COLUMNS = [c for c in DATA_COLUMNS if c != "udi"] + ["etl_run_id"]
_UPSERT_SQL = (
    f"INSERT INTO sensor_readings ({', '.join(DATA_COLUMNS)}, row_hash, etl_run_id) "
    f"VALUES ({', '.join(['%s'] * (len(DATA_COLUMNS) + 2))}) AS new "
    "ON DUPLICATE KEY UPDATE "
    + ", ".join(
        f"{c} = IF(sensor_readings.row_hash <> new.row_hash, new.{c}, sensor_readings.{c})"
        for c in _UPDATE_COLUMNS
    )
    + ", row_hash = new.row_hash"
)
_REJECT_SQL = "INSERT INTO etl_rejects (run_id, line_no, raw_line, reason) VALUES (%s, %s, %s, %s)"
# MySQL's affected-row count for INSERT ... ON DUPLICATE KEY UPDATE.
_AFFECTED_ROWS_MEANING = {1: "inserted", 2: "updated", 0: "unchanged"}


def main(argv: list[str] | None = None) -> int:
    import argparse

    from common.config import load_mysql_settings
    from common.db import connect

    parser = argparse.ArgumentParser(description="Load an AI4I 2020 CSV into MySQL.")
    parser.add_argument("csv_path", type=Path, help="path to ai4i2020.csv")
    parser.add_argument("--force", action="store_true", help="load even if the file is unchanged since the last run")
    parser.add_argument(
        "--report-dir", type=Path, default=DEFAULT_REPORT_DIR,
        help=f"folder for the quality report file run_<run_id>.json (default: {DEFAULT_REPORT_DIR})",
    )
    args = parser.parse_args(argv)

    settings = load_mysql_settings()
    try:
        s = load_file(args.csv_path, lambda: connect(settings), force=args.force, report_dir=args.report_dir)
    except EtlRunFailed as exc:
        print(f"run {exc.run_id}: failed | {exc.reason} (nothing was written)")
        return 1
    if s.status == "skipped":
        print(f"run {s.run_id}: skipped | file unchanged since run {s.unchanged_since_run} (use --force to reload)")
        return 0
    print(
        f"run {s.run_id}: {s.status} | read {s.rows_read} | inserted {s.rows_inserted} | "
        f"updated {s.rows_updated} | unchanged {s.rows_unchanged} | rejected {s.rows_rejected}"
    )
    print(format_summary(s.quality_report))
    if s.report_path is None:
        print(
            f"quality report file not written ({s.report_file_error}); the report is in "
            f"etl_runs.quality_report of run {s.run_id}"
        )
    else:
        print(f"quality report file: {s.report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
