"""ETL entry point: load an AI4I CSV into MySQL and return a run summary.

    python -m etl.load data/raw/ai4i2020.csv

The public interface is one call, load_file(path, conn) -> RunSummary. Reading the
CSV, deriving the simulated columns, hashing and writing all stay behind it.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from etl.simulate import simulate_fields

# AI4I header -> database column, in table order.
CSV_COLUMNS = {
    "UDI": "udi",
    "Product ID": "product_id",
    "Type": "quality_type",
    "Air temperature [K]": "air_temp_k",
    "Process temperature [K]": "process_temp_k",
    "Rotational speed [rpm]": "rotational_speed_rpm",
    "Torque [Nm]": "torque_nm",
    "Tool wear [min]": "tool_wear_min",
    "Machine failure": "machine_failure",
    "TWF": "twf",
    "HDF": "hdf",
    "PWF": "pwf",
    "OSF": "osf",
    "RNF": "rnf",
}
INT_COLUMNS = {"udi", "rotational_speed_rpm", "tool_wear_min"}
DECIMAL_COLUMNS = {"air_temp_k", "process_temp_k", "torque_nm"}
FLAG_COLUMNS = {"machine_failure", "twf", "hdf", "pwf", "osf", "rnf"}
# Everything written to sensor_readings and covered by row_hash (docs/schema.md section 5).
DATA_COLUMNS = list(CSV_COLUMNS.values()) + ["machine_id", "reading_ts"]


class EtlInputError(ValueError):
    """The CSV contains a value that cannot be loaded. The message names the line.

    Ticket 01 stops the whole run on the first bad value. Ticket 02 (D7) will turn
    these into rejects written to etl_rejects instead.
    """


@dataclass(frozen=True)
class RunSummary:
    run_id: int
    status: str
    rows_read: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int


def load_file(path: str | Path, conn) -> RunSummary:
    """Load one AI4I CSV file through `conn` and return what happened."""
    path = Path(path)
    run_id = _start_run(conn, path)
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    rows_read = 0
    try:
        with conn.cursor() as cur:
            for line_no, raw in _read_rows(path):
                rows_read += 1
                record = _clean(raw, line_no)
                affected = cur.execute(_UPSERT_SQL, [record[c] for c in DATA_COLUMNS] + [_row_hash(record), run_id])
                counts[_AFFECTED_ROWS_MEANING[affected]] += 1
    except Exception:
        # Nothing from this file may stay half-written. (The etl_runs row stays
        # 'running' for now; ticket 03 records 'failed' on a separate connection, D9.)
        conn.rollback()
        raise
    summary = RunSummary(
        run_id, "success", rows_read, counts["inserted"], counts["updated"], counts["unchanged"]
    )
    _finish_run(conn, summary)
    conn.commit()
    return summary


def _read_rows(path: Path):
    """Yield (line number in the file, row dict). The header is line 1."""
    # utf-8-sig: the UCI download starts with a UTF-8 BOM, which plain utf-8 would
    # glue onto the first header ("\ufeffUDI"). A file without a BOM reads the same.
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [name for name in CSV_COLUMNS if name not in (reader.fieldnames or [])]
        if missing:
            raise EtlInputError(f"line 1: missing column(s): {', '.join(missing)}")
        for line_no, raw in enumerate(reader, start=2):
            yield line_no, raw


def _clean(raw: dict[str, str], line_no: int) -> dict:
    """Convert one CSV row to typed values, or raise EtlInputError naming the line."""
    record = {}
    for csv_name, column in CSV_COLUMNS.items():
        text = (raw.get(csv_name) or "").strip()
        try:
            record[column] = _convert(column, text)
        except (ValueError, ArithmeticError):
            raise EtlInputError(f"line {line_no}: {csv_name} has invalid value {text!r}") from None
    simulated = simulate_fields(record["udi"], record["machine_failure"])
    record["machine_id"] = simulated.machine_id
    record["reading_ts"] = simulated.reading_ts
    return record


def _convert(column: str, text: str):
    if text == "":
        raise ValueError("empty")
    if column in INT_COLUMNS:
        return int(text)
    if column in DECIMAL_COLUMNS:
        return Decimal(text).quantize(Decimal("0.1"))  # raises InvalidOperation (an ArithmeticError)
    if column in FLAG_COLUMNS:
        if text not in ("0", "1"):
            raise ValueError("flag must be 0 or 1")
        return text == "1"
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
                   rows_inserted = %s, rows_updated = %s, rows_unchanged = %s
               WHERE run_id = %s""",
            (s.status, s.rows_read, s.rows_inserted, s.rows_updated, s.rows_unchanged, s.run_id),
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
        f"updated {s.rows_updated} | unchanged {s.rows_unchanged}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
