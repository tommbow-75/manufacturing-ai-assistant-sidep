"""ETL entry point: load an AI4I CSV into MySQL and return a run summary.

    python -m etl.load data/raw/ai4i2020.csv

The public interface is one call, load_file(path, conn) -> RunSummary. Reading the
CSV, validating, deriving the simulated columns, hashing and writing all stay behind it.
Rows that break an error-level rule (etl/validate.py, D7) go to etl_rejects with their
line number, original text and reason; the other rows load as usual.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

from etl.simulate import simulate_fields
from etl.validate import CSV_COLUMNS, RowValidator

# Everything written to sensor_readings and covered by row_hash (docs/schema.md section 5).
DATA_COLUMNS = list(CSV_COLUMNS.values()) + ["machine_id", "reading_ts"]
REASON_MAX_LENGTH = 255  # etl_rejects.reason VARCHAR(255)


class EtlInputError(ValueError):
    """The file as a whole cannot be loaded (e.g. a missing header column).

    Problems in a single row are not this error: they become rejects (D7).
    """


@dataclass(frozen=True)
class RunSummary:
    run_id: int
    status: str
    rows_read: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int
    rows_rejected: int


def load_file(path: str | Path, conn) -> RunSummary:
    """Load one AI4I CSV file through `conn` and return what happened."""
    path = Path(path)
    run_id = _start_run(conn, path)
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    rows_read = rows_rejected = 0
    validator = RowValidator()
    try:
        with conn.cursor() as cur:
            for line_no, raw_line, raw in _read_rows(path):
                rows_read += 1
                result = validator.check(raw, line_no)
                if not result.ok:
                    rows_rejected += 1
                    cur.execute(_REJECT_SQL, (run_id, line_no, raw_line, _reason(result.errors)))
                    continue
                record = _with_simulated_fields(result.values)
                affected = cur.execute(_UPSERT_SQL, [record[c] for c in DATA_COLUMNS] + [_row_hash(record), run_id])
                counts[_AFFECTED_ROWS_MEANING[affected]] += 1
    except Exception:
        # Nothing from this file may stay half-written, rejects included. (The etl_runs
        # row stays 'running' for now; ticket 03 records 'failed' on a separate
        # connection, D9.)
        conn.rollback()
        raise
    summary = RunSummary(
        run_id, "success", rows_read, counts["inserted"], counts["updated"], counts["unchanged"], rows_rejected
    )
    _finish_run(conn, summary)
    conn.commit()
    return summary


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


def _start_run(conn, path: Path) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO etl_runs (source_file, file_sha256, status) VALUES (%s, %s, 'running')",
            (str(path), _file_sha256(path)),
        )
        run_id = cur.lastrowid
    conn.commit()
    return run_id


def _finish_run(conn, s: RunSummary) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE etl_runs
               SET status = %s, finished_at = NOW(), rows_read = %s,
                   rows_inserted = %s, rows_updated = %s, rows_unchanged = %s, rows_rejected = %s
               WHERE run_id = %s""",
            (s.status, s.rows_read, s.rows_inserted, s.rows_updated, s.rows_unchanged, s.rows_rejected, s.run_id),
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
    args = parser.parse_args(argv)

    conn = connect(load_mysql_settings())
    try:
        s = load_file(args.csv_path, conn)
    except EtlInputError as exc:
        print(f"ETL stopped: {exc}")
        return 1
    finally:
        conn.close()
    print(
        f"run {s.run_id}: {s.status} | read {s.rows_read} | inserted {s.rows_inserted} | "
        f"updated {s.rows_updated} | unchanged {s.rows_unchanged} | rejected {s.rows_rejected}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
