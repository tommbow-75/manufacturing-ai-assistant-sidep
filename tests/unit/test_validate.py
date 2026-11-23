"""Spec for the row validator: one raw CSV row in, cleaned values or error reasons out (D7).

Ranges and their basis: docs/schema.md section 8 (驗證規則).
"""

from decimal import Decimal

import pytest

from etl.validate import RowValidator

# Line 2 of the real AI4I file.
GOOD = {
    "UDI": "1", "Product ID": "M14860", "Type": "M",
    "Air temperature [K]": "298.1", "Process temperature [K]": "308.6",
    "Rotational speed [rpm]": "1551", "Torque [Nm]": "42.8", "Tool wear [min]": "0",
    "Machine failure": "0", "TWF": "0", "HDF": "0", "PWF": "0", "OSF": "0", "RNF": "0",
}


def check(changes):
    """Check GOOD with some fields replaced, on a fresh validator."""
    return RowValidator().check({**GOOD, **changes})


def test_a_real_ai4i_row_passes_with_typed_values():
    result = RowValidator().check(GOOD)

    assert result.ok
    assert result.errors == ()
    assert result.values == {
        "udi": 1, "product_id": "M14860", "quality_type": "M",
        "air_temp_k": Decimal("298.1"), "process_temp_k": Decimal("308.6"),
        "rotational_speed_rpm": 1551, "torque_nm": Decimal("42.8"), "tool_wear_min": 0,
        "machine_failure": False, "twf": False, "hdf": False, "pwf": False, "osf": False, "rnf": False,
    }


# --- missing values ----------------------------------------------------------------


def test_empty_or_blank_value_is_rejected_as_missing():
    assert check({"Torque [Nm]": ""}).errors == ("Torque [Nm]: missing value",)
    assert check({"Type": "   "}).errors == ("Type: missing value",)


def test_field_absent_from_a_short_row_is_rejected_as_missing():
    # csv rows shorter than the header give None for the missing trailing fields.
    result = check({"OSF": None, "RNF": None})

    assert not result.ok
    assert result.values is None
    assert result.errors == ("OSF: missing value", "RNF: missing value")


# --- type errors -------------------------------------------------------------------


def test_integer_column_rejects_text_decimals_and_python_only_spellings():
    assert check({"Rotational speed [rpm]": "abc"}).errors == (
        "Rotational speed [rpm]: not an integer: 'abc'",
    )
    assert check({"Tool wear [min]": "3.5"}).errors == ("Tool wear [min]: not an integer: '3.5'",)
    # int() would accept "1_000"; a CSV export never writes that, so it is not a number here.
    assert check({"UDI": "1_000"}).errors == ("UDI: not an integer: '1_000'",)


def test_decimal_column_rejects_text_nan_infinity_and_exponents():
    for bad in ("abc", "NaN", "Infinity", "4e1", "1_0"):
        assert check({"Torque [Nm]": bad}).errors == (f"Torque [Nm]: not a decimal number: {bad!r}",)


def test_decimal_with_more_than_one_decimal_place_is_rejected_not_rounded():
    # DECIMAL(5,1) would round 42.85 silently; the ETL must not change values (D7-C).
    assert check({"Torque [Nm]": "42.85"}).errors == (
        "Torque [Nm]: more than 1 decimal place: '42.85'",
    )
    # A trailing zero is the same value, not extra precision.
    assert check({"Torque [Nm]": "42.80"}).values["torque_nm"] == Decimal("42.8")


def test_flag_must_be_exactly_0_or_1():
    assert check({"Machine failure": "1", "TWF": "1"}).values["twf"] is True
    for bad in ("2", "-1", "yes", "true", "1.0"):
        assert check({"HDF": bad}).errors == (f"HDF: flag must be 0 or 1, got {bad!r}",)


# --- Type and Product ID -----------------------------------------------------------


def test_type_accepts_only_l_m_h_in_upper_case():
    for good in ("L", "M", "H"):
        assert check({"Type": good}).values["quality_type"] == good
    for bad in ("X", "m", "LM"):
        assert check({"Type": bad}).errors == (f"Type: must be L, M or H, got {bad!r}",)


def test_product_id_longer_than_the_column_is_rejected():
    # sensor_readings.product_id is VARCHAR(10).
    assert check({"Product ID": "M123456789"}).ok
    assert check({"Product ID": "M1234567890"}).errors == (
        "Product ID: longer than 10 characters: 'M1234567890'",
    )


# --- physical ranges (loose, docs/schema.md section 8) -----------------------------

# (CSV column, lowest allowed, highest allowed, just below, just above): from the spec table.
RANGES = [
    ("UDI", "1", "99999999", "0", "100000000"),
    ("Air temperature [K]", "250.0", "350.0", "249.9", "350.1"),
    ("Process temperature [K]", "250.0", "400.0", "249.9", "400.1"),
    ("Rotational speed [rpm]", "0", "10000", "-1", "10001"),
    ("Torque [Nm]", "0.0", "200.0", "-0.1", "200.1"),
    ("Tool wear [min]", "0", "1000", "-1", "1001"),
]


@pytest.mark.parametrize("column, low, high, below, above", RANGES, ids=[r[0] for r in RANGES])
def test_value_on_the_range_boundary_passes(column, low, high, below, above):
    assert check({column: low}).ok
    assert check({column: high}).ok


@pytest.mark.parametrize("column, low, high, below, above", RANGES, ids=[r[0] for r in RANGES])
def test_value_just_outside_the_range_is_rejected(column, low, high, below, above):
    assert check({column: below}).errors == (f"{column}: out of range {low} to {high}: {below!r}",)
    assert check({column: above}).errors == (f"{column}: out of range {low} to {high}: {above!r}",)


def test_extreme_values_from_the_real_file_pass():
    # Min and max of every sensor column in ai4i2020.csv (10,000 rows).
    for changes in (
        {"Air temperature [K]": "295.3", "Process temperature [K]": "305.7",
         "Rotational speed [rpm]": "1168", "Torque [Nm]": "3.8", "Tool wear [min]": "0"},
        {"Air temperature [K]": "304.5", "Process temperature [K]": "313.8",
         "Rotational speed [rpm]": "2886", "Torque [Nm]": "76.6", "Tool wear [min]": "253"},
    ):
        assert check(changes).ok


# --- rules across rows and whole-row shape -----------------------------------------


def test_second_occurrence_of_a_udi_is_rejected_and_the_first_is_kept():
    validator = RowValidator()
    first = validator.check(GOOD, line_no=2)
    other = validator.check({**GOOD, "UDI": "2"}, line_no=3)
    again = validator.check({**GOOD, "Torque [Nm]": "50.0"}, line_no=4)

    assert first.ok and other.ok
    assert again.errors == ("UDI: duplicate of line 2",)


def test_a_udi_whose_first_row_was_rejected_still_counts_as_seen():
    # Which of two conflicting versions is right is not the ETL's call (D7-C):
    # neither silently wins.
    validator = RowValidator()
    assert not validator.check({**GOOD, "Torque [Nm]": "999"}, line_no=2).ok

    assert validator.check(GOOD, line_no=3).errors == ("UDI: duplicate of line 2",)


def test_a_new_validator_starts_with_no_udis_seen():
    RowValidator().check(GOOD)

    assert RowValidator().check(GOOD).ok


def test_every_broken_field_of_a_row_is_reported_in_column_order():
    result = check({"Type": "X", "Torque [Nm]": "999", "RNF": ""})

    assert result.errors == (
        "Type: must be L, M or H, got 'X'",
        "Torque [Nm]: out of range 0.0 to 200.0: '999'",
        "RNF: missing value",
    )


def test_values_beyond_the_header_are_rejected():
    # csv rows longer than the header put the extra values under the key None.
    assert check({None: ["7"]}).errors == ("row has 1 value(s) more than the header",)
