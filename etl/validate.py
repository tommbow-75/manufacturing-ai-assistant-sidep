"""Row validation for the AI4I CSV: one raw row in, cleaned values or error reasons out.

    validator = RowValidator()          # one per ETL run (it remembers the udis seen)
    result = validator.check(raw_row)   # raw_row: {CSV header: text}
    if result.ok: use result.values     # {database column: typed value}
    else:         store result.errors   # every reason, not just the first

Error-level rules only (D7): a row that breaks one is rejected, never repaired.
Warning-level checks (label consistency, Product ID letter vs Type, temperature
difference) belong to the quality report (etl/quality.py) and do not reject a row.
Ranges and their basis: docs/schema.md section 8.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from decimal import Decimal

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

# Plain digits only: int() and Decimal() also accept "1_000", "NaN", "Infinity" and "4e1",
# which no CSV export of these sensors writes. A sign is allowed so that a negative
# value is reported as out of range, which is the more useful reason.
_INTEGER = re.compile(r"[+-]?\d+")
_DECIMAL = re.compile(r"[+-]?\d+(\.\d+)?")
_ONE_PLACE = Decimal("0.1")
QUALITY_TYPES = ("L", "M", "H")
PRODUCT_ID_MAX_LENGTH = 10  # sensor_readings.product_id VARCHAR(10)

# Loose physical limits, inclusive (D7). Wide enough that no real AI4I row comes close;
# they only catch values that cannot be a reading of this machine (a typo such as a
# torque of 999 Nm, a unit mix-up such as a temperature in deg C). Basis for each
# number: docs/schema.md section 8.
RANGES = {
    "udi": (1, 99_999_999),
    "air_temp_k": (Decimal("250.0"), Decimal("350.0")),
    "process_temp_k": (Decimal("250.0"), Decimal("400.0")),
    "rotational_speed_rpm": (0, 10_000),
    "torque_nm": (Decimal("0.0"), Decimal("200.0")),
    "tool_wear_min": (0, 1_000),
}


@dataclass(frozen=True)
class RowCheck:
    """The verdict on one row: `values` when it passed, `errors` when it did not."""

    values: dict | None = None
    errors: tuple[str, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return not self.errors


class RowValidator:
    """Checks the rows of one file. Create one per run: duplicate detection spans rows."""

    def __init__(self) -> None:
        self._udi_first_line: dict[int, int | None] = {}

    def check(self, raw_row: Mapping[str | None, object], line_no: int | None = None) -> RowCheck:
        """Validate one row as csv.DictReader yields it: {header: text}.

        Fields missing from a short row may be None; values beyond the header sit
        under the key None (DictReader's convention). `line_no` is only used to say
        where a duplicate udi first appeared.
        """
        values, errors = {}, []
        extra = raw_row.get(None)
        if extra:
            errors.append(f"row has {len(extra)} value(s) more than the header")
        for csv_name, column in CSV_COLUMNS.items():
            text = (raw_row.get(csv_name) or "").strip()
            try:
                values[column] = _in_range(column, _parse(column, text), text)
            except _Invalid as exc:
                errors.append(f"{csv_name}: {exc}")
        errors.extend(self._duplicate_udi(raw_row, line_no))
        if errors:
            return RowCheck(errors=tuple(errors))
        return RowCheck(values=values)

    def _duplicate_udi(self, raw_row, line_no):
        """The second and later rows with the same udi are rejected; the first is kept.

        A udi counts as seen once it parses, even when its row was rejected for
        another reason: picking one of two conflicting versions is not the ETL's call.
        """
        text = (raw_row.get("UDI") or "").strip()
        if not _INTEGER.fullmatch(text):
            return []  # already reported as missing or not an integer
        udi = int(text)
        if udi not in self._udi_first_line:
            self._udi_first_line[udi] = line_no
            return []
        first = self._udi_first_line[udi]
        return [f"UDI: duplicate of line {first}" if first else "UDI: duplicate of an earlier row"]


class _Invalid(ValueError):
    """One field broke one rule; the message is the reason without the field name."""


def _in_range(column: str, value, text: str):
    if column in RANGES:
        low, high = RANGES[column]
        if not low <= value <= high:
            raise _Invalid(f"out of range {low} to {high}: {text!r}")
    return value


def _parse(column: str, text: str):
    if text == "":
        raise _Invalid("missing value")
    if column in INT_COLUMNS:
        if not _INTEGER.fullmatch(text):
            raise _Invalid(f"not an integer: {text!r}")
        return int(text)
    if column in DECIMAL_COLUMNS:
        if not _DECIMAL.fullmatch(text):
            raise _Invalid(f"not a decimal number: {text!r}")
        value = Decimal(text)
        if value != value.quantize(_ONE_PLACE):
            # Rejected, not rounded: DECIMAL(5,1) would round it silently (D7-C).
            raise _Invalid(f"more than 1 decimal place: {text!r}")
        return value.quantize(_ONE_PLACE)  # "42.80" -> 42.8, so row_hash sees one spelling
    if column in FLAG_COLUMNS:
        if text not in ("0", "1"):
            raise _Invalid(f"flag must be 0 or 1, got {text!r}")
        return text == "1"
    if column == "quality_type":
        if text not in QUALITY_TYPES:
            raise _Invalid(f"must be L, M or H, got {text!r}")
        return text
    if len(text) > PRODUCT_ID_MAX_LENGTH:
        raise _Invalid(f"longer than {PRODUCT_ID_MAX_LENGTH} characters: {text!r}")
    return text
