"""The table description query_sql shows the LLM (D31): what each whitelisted table and
column means, which values are simulated, and how to query the JSON quality report.

Source: docs/schema.md. The column lists are checked against the real tables by
tests/integration/test_mcp_query_sql.py (same names, same order), so a schema change that
is not described here fails the tests.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TableDoc:
    name: str
    summary: str
    columns: dict[str, str]  # column -> meaning, in table order
    notes: tuple[str, ...] = ()


TABLE_DOCS: tuple[TableDoc, ...] = (
    TableDoc(
        name="sensor_readings",
        summary="Cleaned AI4I 2020 readings, one row per record (10,000 rows). Main table.",
        columns={
            "udi": "record number from the source file (primary key, 1-10000); also its time order",
            "product_id": "product serial, e.g. M14860; first letter = quality_type",
            "quality_type": "product quality grade: 'L', 'M' or 'H'",
            "machine_id": "machine number 1-10 (SIMULATED); 'machine 3' means machine_id = 3",
            "reading_ts": "reading time (SIMULATED), DATETIME",
            "air_temp_k": "air temperature [K], DECIMAL(5,1)",
            "process_temp_k": "process temperature [K], DECIMAL(5,1)",
            "rotational_speed_rpm": "spindle speed [rpm]",
            "torque_nm": "torque [Nm], DECIMAL(5,1)",
            "tool_wear_min": "tool wear [min]",
            "machine_failure": "1 = the machine failed on this reading, else 0 (prediction target)",
            "twf": "failure mode flag 0/1: tool wear failure",
            "hdf": "failure mode flag 0/1: heat dissipation failure",
            "pwf": "failure mode flag 0/1: power failure",
            "osf": "failure mode flag 0/1: overstrain failure",
            "rnf": "failure mode flag 0/1: random failure",
            "row_hash": "SHA-256 of the cleaned values (ETL bookkeeping)",
            "etl_run_id": "etl_runs.run_id of the run that last inserted or changed the row",
            "created_at": "when the row was first written",
            "updated_at": "when the row was last changed",
        },
        notes=(
            "machine_id and reading_ts are SIMULATED (ADR-003): AI4I has neither. reading_ts = "
            "2026-10-01 00:00:00 + (udi - 1) minutes, so the data covers 2026-10-01 to 2026-10-07 22:39. "
            "'Last week' or 'recently' means relative to MAX(reading_ts), not NOW(): "
            "WHERE reading_ts > (SELECT MAX(reading_ts) FROM sensor_readings) - INTERVAL 7 DAY.",
            "By design, failures after udi 5000 (day 4 on) lean towards machine 3; say so when "
            "machine 3 stands out: it is a demonstration scenario, not a finding.",
            "Failure rate = AVG(machine_failure) (flags are 0/1); count failures with SUM(machine_failure).",
        ),
    ),
    TableDoc(
        name="machines",
        summary="Machine master data, 10 rows, entirely SIMULATED.",
        columns={
            "machine_id": "1-10, joins sensor_readings.machine_id",
            "machine_name": "'Machine 01' ... 'Machine 10'",
            "is_simulated": "always 1",
        },
    ),
    TableDoc(
        name="etl_runs",
        summary="One row per ETL execution: when, which file, how many rows, and the data quality report.",
        columns={
            "run_id": "run number, increasing; the latest run has MAX(run_id)",
            "source_file": "CSV path that was loaded",
            "file_sha256": "SHA-256 of the file (an unchanged file is 'skipped')",
            "status": "'running', 'success', 'failed' or 'skipped' (same file as the last success, nothing read)",
            "started_at": "start time",
            "finished_at": "end time (NULL while running)",
            "rows_read": "data rows read from the file",
            "rows_inserted": "new rows written",
            "rows_updated": "existing rows whose values changed",
            "rows_unchanged": "rows already identical",
            "rows_rejected": "rows rejected by validation (stored in etl_rejects, which this tool cannot read)",
            "error_message": "why a 'failed' run failed",
            "quality_report": "JSON data quality report; 'success' runs only, else NULL",
        },
        notes=(
            "'Last ETL' usually means the latest 'success' run: WHERE status = 'success' ORDER BY run_id DESC LIMIT 1. "
            "'skipped' and 'failed' runs write no data and have all counts 0.",
            "quality_report JSON paths (use JSON_EXTRACT(quality_report, '<path>') or quality_report->>'<path>'): "
            "$.run.rows_read, $.run.rows_rejected, $.run.rows_passed; "
            "$.warnings.failure_without_mode.count (machine_failure = 1 but no failure mode flag set); "
            "$.warnings.mode_without_failure.count and $.warnings.mode_without_failure.by_mode.rnf "
            "(a mode flag set but machine_failure = 0; also .twf .hdf .pwf .osf); "
            "$.warnings.product_id_type_mismatch.count; $.warnings.temp_diff_out_of_range.count; "
            "each warning also has .sample_udis (up to 10 udi values) and .description; "
            "$.failure_rate_by_machine.machines is an array of {machine_id, all, first_half, second_half}, "
            "each period {rows, failures, failure_rate} (first_half: udi <= 5000), e.g. "
            "$.failure_rate_by_machine.machines[2].second_half.failure_rate is machine 3 "
            "(index = machine_id - 1); $.failure_rate_by_machine.total.all.failure_rate.",
        ),
    ),
    TableDoc(
        name="prediction_logs",
        summary="One row per reading answered by the prediction API (POST /predict); best-effort monitoring log.",
        columns={
            "log_id": "row number in write order",
            "request_id": "UUID of one /predict call; shared by the readings of one batch",
            "item_index": "position of the reading in that call, from 0",
            "predicted_at": "when it was logged, DATETIME(3), server clock",
            "model_version": "model that answered",
            "quality_type": "input: 'L', 'M' or 'H'",
            "air_temp_k": "input: air temperature [K]",
            "process_temp_k": "input: process temperature [K]",
            "rotational_speed_rpm": "input: spindle speed [rpm]",
            "torque_nm": "input: torque [Nm]",
            "tool_wear_min": "input: tool wear [min]",
            "failure_probability": "predicted probability of failure, 0-1",
            "threshold": "decision threshold of that model version (cost-based)",
            "failure_predicted": "1 when failure_probability >= threshold",
        },
        notes=(
            "No machine_id: the API receives bare readings; prediction_logs cannot be joined to sensor_readings.",
        ),
    ),
)

NOT_AVAILABLE = (
    "etl_rejects (rejected source lines) is not available: its raw_line column holds the source file "
    "text verbatim. Use etl_runs.rows_rejected for counts."
)


def query_sql_description(*, tables: tuple[str, ...], row_limit: int, timeout_s: int) -> str:
    """The tool description: rules first, then every whitelisted table and its columns."""
    lines = [
        "Run one read-only SELECT on the factory MySQL 8.4 database and get the rows back "
        "(columns, rows, row_count, truncated).",
        "",
        "Rules (checked before running; the database account is read-only as well):",
        "- Exactly one SELECT statement. WITH ... SELECT, UNION, subqueries, JOIN and JSON_TABLE are fine. "
        "No INSERT/UPDATE/DELETE/DDL, no ';' between statements, no comments, no @variables, no SLEEP/BENCHMARK.",
        f"- Only these tables, written without a database prefix: {', '.join(tables)}.",
        f"- At most {row_limit} rows come back. truncated = true means more rows matched: "
        "aggregate (COUNT, AVG, GROUP BY) or filter instead of reading raw rows.",
        f"- A query is stopped after {timeout_s} seconds.",
        "- MySQL syntax: JSON_EXTRACT(col, '$.a.b') or col->>'$.a.b'; dates with DATE(ts), "
        "ts - INTERVAL 7 DAY, DATE_FORMAT(ts, '%Y-%m-%d %H:00'); flags are 0/1, so AVG(flag) is a rate.",
        "- If a query is rejected or fails, read the message, fix the SQL and try again.",
        "",
        "Tables:",
    ]
    for doc in TABLE_DOCS:
        if doc.name not in tables:
            continue
        lines.append(f"{doc.name}: {doc.summary}")
        lines.extend(f"  - {column}: {meaning}" for column, meaning in doc.columns.items())
        lines.extend(f"  Note: {note}" for note in doc.notes)
    lines.append(NOT_AVAILABLE)
    return "\n".join(lines)
