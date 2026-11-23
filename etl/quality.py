"""Data-quality report for one ETL run: cleaned records in, one JSON-ready dict out.

    report = QualityReport()
    for record in records:          # rows that passed validation, with simulated columns
        report.add(record)
    data = report.to_dict(run_id=..., source_file=..., file_sha256=...,
                          rows_read=..., rows_rejected=..., generated_at=...)

Warning-level rules only (D7): a warning is counted and listed, the record is still
loaded as it is. Nothing here rejects or changes a record. The dict holds plain JSON
types only, so the same object can go to the database column, the JSON file and the
terminal summary unchanged (D10). Rules and their basis: docs/schema.md section 8.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal

from etl.simulate import DRIFT_MACHINE, DRIFT_START_UDI

FAILURE_MODES = ("twf", "hdf", "pwf", "osf", "rnf")
SAMPLE_SIZE = 10  # example udis listed per warning: the smallest ones, so the list is stable
RATE_DIGITS = 4   # failure_rate is rounded; rows and failures stay exact, so it can be recomputed

# Failure rates are also split where the simulated machine-3 drift starts (ADR-003,
# docs/schema.md section 4), so the report shows whether that scenario holds.
SPLIT_UDI = DRIFT_START_UDI
PERIODS = ("all", "first_half", "second_half")  # every row, udi <= SPLIT_UDI, udi > SPLIT_UDI

# Rule ④: AI4I makes the process temperature "air temperature + 10 K" plus noise with a
# standard deviation of 1 K (docs/ai4i-data-guide.html, UCI description). A difference
# more than 3 sigma away from 10 K is unlikely to come from that process (about 3 in
# 1,000 rows if the noise were normal), so 7.0 to 13.0 K, limits included, is expected.
# Not the HDF condition (difference < 8.6 K together with speed < 1380 rpm): HDF is a
# real failure the data models, this rule looks for a reading that does not fit at all.
TEMP_DIFF_EXPECTED_K = Decimal("10.0")
TEMP_DIFF_TOLERANCE_K = Decimal("3.0")
TEMP_DIFF_MIN_K = TEMP_DIFF_EXPECTED_K - TEMP_DIFF_TOLERANCE_K
TEMP_DIFF_MAX_K = TEMP_DIFF_EXPECTED_K + TEMP_DIFF_TOLERANCE_K

# Rule code -> what it checks. The order is the order of the report and the summary.
RULES = {
    "failure_without_mode": "machine_failure = 1 but all five failure modes (TWF, HDF, PWF, OSF, RNF) are 0",
    "mode_without_failure": "at least one failure mode is 1 but machine_failure = 0 (by_mode: rows per mode)",
    "product_id_type_mismatch": "first letter of product_id differs from quality_type (case-sensitive)",
    "temp_diff_out_of_range": "process_temp_k - air_temp_k outside limits_k (limits included)",
}
TEMP_DIFF_BASIS = (
    "AI4I generates process temperature as air temperature + 10 K with noise of standard "
    "deviation 1 K; the limits are 10 K +/- 3 sigma. Not the HDF condition (< 8.6 K with "
    "speed < 1380 rpm)."
)


class QualityReport:
    """Collects warnings over the records of one run; to_dict() gives the report."""

    def __init__(self):
        self._hits: dict[str, list[int]] = {rule: [] for rule in RULES}
        self._unflagged_modes = dict.fromkeys(FAILURE_MODES, 0)
        self._rows = 0
        # machine_id -> period -> [rows, failures]
        self._by_machine: dict[int, dict[str, list[int]]] = {}

    def add(self, record: Mapping) -> None:
        """Check one cleaned record (validator values plus machine_id). Never changes it."""
        self._rows += 1
        udi = record["udi"]
        self._count_failure(record)
        modes = [m for m in FAILURE_MODES if record[m]]
        if record["machine_failure"] and not modes:
            self._hits["failure_without_mode"].append(udi)
        if modes and not record["machine_failure"]:
            self._hits["mode_without_failure"].append(udi)
            for m in modes:
                self._unflagged_modes[m] += 1
        if record["product_id"][:1] != record["quality_type"]:
            self._hits["product_id_type_mismatch"].append(udi)
        if not TEMP_DIFF_MIN_K <= record["process_temp_k"] - record["air_temp_k"] <= TEMP_DIFF_MAX_K:
            self._hits["temp_diff_out_of_range"].append(udi)

    def _count_failure(self, record: Mapping) -> None:
        periods = self._by_machine.setdefault(record["machine_id"], {p: [0, 0] for p in PERIODS})
        half = "first_half" if record["udi"] <= SPLIT_UDI else "second_half"
        for period in ("all", half):
            periods[period][0] += 1
            periods[period][1] += 1 if record["machine_failure"] else 0

    def _failure_rates(self) -> dict:
        machines = []
        total = {p: [0, 0] for p in PERIODS}
        for machine_id in sorted(self._by_machine):
            counts = self._by_machine[machine_id]
            machines.append({"machine_id": machine_id, **{p: _rate(*counts[p]) for p in PERIODS}})
            for p in PERIODS:
                total[p][0] += counts[p][0]
                total[p][1] += counts[p][1]
        return {
            "split_udi": SPLIT_UDI,
            "periods": {"all": "every row", "first_half": f"udi <= {SPLIT_UDI}", "second_half": f"udi > {SPLIT_UDI}"},
            "drift_machine": DRIFT_MACHINE,
            "note": "machine_id is SIMULATED; the drift of the drift_machine after split_udi is designed (ADR-003)",
            "machines": machines,
            "total": {p: _rate(*total[p]) for p in PERIODS},
        }

    def to_dict(
        self,
        *,
        run_id: int,
        source_file: str,
        file_sha256: str,
        rows_read: int,
        rows_rejected: int,
        generated_at: datetime,
    ) -> dict:
        """The whole report, in JSON types only (str, int, float, bool, None, list, dict)."""
        warnings = {}
        for rule, description in RULES.items():
            udis = self._hits[rule]
            warnings[rule] = {"description": description, "count": len(udis), "sample_udis": sorted(udis)[:SAMPLE_SIZE]}
        warnings["mode_without_failure"]["by_mode"] = dict(self._unflagged_modes)
        warnings["temp_diff_out_of_range"]["limits_k"] = {"min": float(TEMP_DIFF_MIN_K), "max": float(TEMP_DIFF_MAX_K)}
        warnings["temp_diff_out_of_range"]["basis"] = TEMP_DIFF_BASIS
        return {
            "run": {
                "run_id": run_id,
                "source_file": source_file,
                "file_sha256": file_sha256,
                "generated_at": generated_at.isoformat(timespec="seconds"),
                "rows_read": rows_read,
                "rows_rejected": rows_rejected,
                "rows_passed": self._rows,
            },
            "sample_size": SAMPLE_SIZE,
            "warnings": warnings,
            "failure_rate_by_machine": self._failure_rates(),
        }


def _rate(rows: int, failures: int) -> dict:
    """Counts and their failure rate; no rate (None) for a period without rows."""
    return {"rows": rows, "failures": failures, "failure_rate": round(failures / rows, RATE_DIGITS) if rows else None}


SUMMARY_SAMPLES = 5  # example udis per warning in the terminal summary (the JSON has SAMPLE_SIZE)


def format_summary(report: Mapping) -> str:
    """The terminal summary of a report, read from the dict alone.

    Nothing is recomputed here, so the summary cannot disagree with the JSON file or
    the database column built from the same dict.
    """
    lines = ["quality report (warnings only: these rows were loaded unchanged)"]
    for rule, w in report["warnings"].items():
        line = f"  {rule:<28}{w['count']:>5}"
        if w["sample_udis"]:
            shown = ", ".join(str(u) for u in w["sample_udis"][:SUMMARY_SAMPLES])
            line += f"  udi {shown}" + (", ..." if w["count"] > SUMMARY_SAMPLES else "")
        lines.append(line)
    rates = report["failure_rate_by_machine"]
    split = rates["split_udi"]
    lines.append(f"{'failure rate by machine':<30}{f'udi<={split}':>10}{f'udi>{split}':>10}{'all':>10}")
    for m in rates["machines"]:
        label = f"machine {m['machine_id']:>2}" + (" (drift, ADR-003)" if m["machine_id"] == rates["drift_machine"] else "")
        lines.append(_rate_line(label, m))
    lines.append(_rate_line("total", rates["total"]))
    return "\n".join(lines)


def _rate_line(label: str, periods: Mapping) -> str:
    cells = [_percent(periods[p]["failure_rate"]) for p in ("first_half", "second_half", "all")]
    return f"  {label:<28}" + "".join(f"{c:>10}" for c in cells)


def _percent(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:.2%}"
