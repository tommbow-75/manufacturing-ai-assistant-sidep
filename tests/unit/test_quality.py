"""Spec for the quality report: cleaned records in, one JSON-ready dict out (D7, D10, D18).

The report only records warnings. It never rejects or changes a record.
Rules and their basis: docs/schema.md section 8 (警告級規則).
"""

import json
from datetime import datetime, timezone
from decimal import Decimal

from etl.quality import QualityReport, format_summary

# Line 2 of the real AI4I file, as the validator returns it, plus the simulated columns.
GOOD = {
    "udi": 1, "product_id": "M14860", "quality_type": "M",
    "air_temp_k": Decimal("298.1"), "process_temp_k": Decimal("308.6"),
    "rotational_speed_rpm": 1551, "torque_nm": Decimal("42.8"), "tool_wear_min": 0,
    "machine_failure": False, "twf": False, "hdf": False, "pwf": False, "osf": False, "rnf": False,
    "machine_id": 1, "reading_ts": datetime(2026, 10, 1, 0, 0),
}
RUN = {
    "run_id": 7, "source_file": "data/raw/ai4i2020.csv", "file_sha256": "ab" * 32,
    "rows_read": 0, "rows_rejected": 0, "generated_at": datetime(2026, 11, 23, 9, 30, 5, tzinfo=timezone.utc),
}


def record(udi, **changes):
    return {**GOOD, "udi": udi, **changes}


def build(records, **run):
    report = QualityReport()
    for r in records:
        report.add(r)
    return report.to_dict(**{**RUN, **run})


def warning(report, rule):
    return report["warnings"][rule]


# --- ① machine_failure = 1 but no failure mode -------------------------------------

def test_failure_without_any_mode_is_a_warning():
    report = build([
        record(1),
        record(2, machine_failure=True),                 # no mode: warning
        record(3, machine_failure=True, twf=True),       # explained by TWF: fine
        record(4, machine_failure=True),                 # no mode: warning
    ])

    assert warning(report, "failure_without_mode")["count"] == 2
    assert warning(report, "failure_without_mode")["sample_udis"] == [2, 4]


def test_samples_are_the_ten_smallest_udis_whatever_the_input_order():
    udis = [15, 3, 12, 1, 9, 20, 7, 18, 5, 11, 2, 14]  # 12 hits, not in order
    report = build([record(u, machine_failure=True) for u in udis])

    assert warning(report, "failure_without_mode")["count"] == 12
    assert warning(report, "failure_without_mode")["sample_udis"] == [1, 2, 3, 5, 7, 9, 11, 12, 14, 15]


def test_a_rule_with_no_hit_is_still_listed_with_zero():
    report = build([record(1)])

    assert warning(report, "failure_without_mode")["count"] == 0
    assert warning(report, "failure_without_mode")["sample_udis"] == []


# --- ② a failure mode is 1 but machine_failure = 0 ---------------------------------

def test_mode_without_failure_is_a_warning_and_says_which_modes():
    report = build([
        record(1),
        record(2, rnf=True),                              # RNF without failure: warning
        record(3, machine_failure=True, rnf=True),        # consistent: fine
        record(4, hdf=True, rnf=True),                    # two modes, still one row
        record(5, rnf=True),
    ])

    w = warning(report, "mode_without_failure")
    assert (w["count"], w["sample_udis"]) == (3, [2, 4, 5])
    assert w["by_mode"] == {"twf": 0, "hdf": 1, "pwf": 0, "osf": 0, "rnf": 3}


def test_a_consistent_failure_is_neither_warning():
    report = build([record(1, machine_failure=True, osf=True, pwf=True)])

    assert warning(report, "failure_without_mode")["count"] == 0
    assert warning(report, "mode_without_failure")["count"] == 0


# --- ③ Product ID letter does not match Type ---------------------------------------

def test_product_id_letter_that_differs_from_type_is_a_warning():
    report = build([
        record(1, product_id="M14860", quality_type="M"),   # matches
        record(2, product_id="L47181", quality_type="H"),   # mismatch
        record(3, product_id="H29424", quality_type="H"),   # matches
        record(4, product_id="m14863", quality_type="M"),   # lower case is not the letter M
        record(5, product_id="14864", quality_type="M"),    # no letter at all
    ])

    w = warning(report, "product_id_type_mismatch")
    assert (w["count"], w["sample_udis"]) == (3, [2, 4, 5])


# --- ④ process − air temperature outside 10 K ± 3 K --------------------------------
# AI4I generates process temperature as air temperature + 10 K plus noise with a
# standard deviation of 1 K, so 3 sigma around 10 K is 7.0 to 13.0 K, both included.

def temps(udi, air, process):
    return record(udi, air_temp_k=Decimal(air), process_temp_k=Decimal(process))


def test_temperature_difference_on_the_limits_is_fine():
    report = build([temps(1, "300.0", "307.0"), temps(2, "300.0", "313.0"), temps(3, "298.1", "308.6")])

    assert warning(report, "temp_diff_out_of_range")["count"] == 0


def test_temperature_difference_just_outside_the_limits_is_a_warning():
    report = build([
        temps(1, "300.0", "306.9"),    # 6.9 K: too small
        temps(2, "300.0", "313.1"),    # 13.1 K: too large
        temps(3, "305.0", "304.0"),    # process colder than air
        temps(4, "300.0", "310.0"),    # 10.0 K: fine
    ])

    w = warning(report, "temp_diff_out_of_range")
    assert (w["count"], w["sample_udis"]) == (3, [1, 2, 3])


def test_temperature_rule_is_not_the_hdf_condition():
    # HDF fires below 8.6 K (with low speed); 8.0 K is unusual for HDF but normal here.
    report = build([temps(1, "300.0", "308.0")])

    assert warning(report, "temp_diff_out_of_range")["count"] == 0


# --- the report only records: it never changes a record ----------------------------

def test_adding_a_record_leaves_it_unchanged():
    flagged = record(9, product_id="L1", quality_type="H", machine_failure=True,
                     air_temp_k=Decimal("300.0"), process_temp_k=Decimal("300.0"))
    before = dict(flagged)

    QualityReport().add(flagged)

    assert flagged == before


# --- the report explains itself: run metadata and rule definitions -------------------

def test_report_carries_the_run_metadata():
    report = build([record(1), record(2)], rows_read=3, rows_rejected=1)

    assert report["run"] == {
        "run_id": 7, "source_file": "data/raw/ai4i2020.csv", "file_sha256": "ab" * 32,
        "generated_at": "2026-11-23T09:30:05+00:00",
        "rows_read": 3, "rows_rejected": 1, "rows_passed": 2,
    }


def test_every_warning_says_what_it_checks():
    report = build([record(1)])

    for rule, w in report["warnings"].items():
        assert w["description"], rule
    assert report["warnings"]["temp_diff_out_of_range"]["limits_k"] == {"min": 7.0, "max": 13.0}
    assert report["warnings"]["temp_diff_out_of_range"]["basis"]
    assert report["sample_size"] == 10


# --- failure rate per machine, whole run and before / after udi 5000 (ADR-003) -------

def test_failure_rate_per_machine_and_per_half():
    report = build([
        record(1, machine_id=1), record(2, machine_id=1, machine_failure=True, twf=True),
        record(6001, machine_id=1, machine_failure=True, twf=True), record(6002, machine_id=1),
        record(3, machine_id=3), record(5000, machine_id=3, machine_failure=True, osf=True),  # 5000: first half
        record(5001, machine_id=3, machine_failure=True, osf=True),
        record(7000, machine_id=3, machine_failure=True, osf=True),
        record(4, machine_id=2),
    ])

    rates = report["failure_rate_by_machine"]
    assert rates["split_udi"] == 5000
    assert rates["drift_machine"] == 3
    assert rates["machines"] == [
        {"machine_id": 1,
         "all": {"rows": 4, "failures": 2, "failure_rate": 0.5},
         "first_half": {"rows": 2, "failures": 1, "failure_rate": 0.5},
         "second_half": {"rows": 2, "failures": 1, "failure_rate": 0.5}},
        {"machine_id": 2,
         "all": {"rows": 1, "failures": 0, "failure_rate": 0.0},
         "first_half": {"rows": 1, "failures": 0, "failure_rate": 0.0},
         "second_half": {"rows": 0, "failures": 0, "failure_rate": None}},   # no row: no rate
        {"machine_id": 3,
         "all": {"rows": 4, "failures": 3, "failure_rate": 0.75},
         "first_half": {"rows": 2, "failures": 1, "failure_rate": 0.5},
         "second_half": {"rows": 2, "failures": 2, "failure_rate": 1.0}},
    ]
    assert rates["total"] == {
        "all": {"rows": 9, "failures": 5, "failure_rate": 0.5556},
        "first_half": {"rows": 5, "failures": 2, "failure_rate": 0.4},
        "second_half": {"rows": 4, "failures": 3, "failure_rate": 0.75},
    }


def test_failure_rate_counts_machine_failure_whatever_the_modes_say():
    # A failure without any mode (rule ①) is still a failure of that machine.
    report = build([record(1, machine_id=5, machine_failure=True), record(2, machine_id=5), record(3, machine_id=5)])

    assert report["failure_rate_by_machine"]["machines"][0]["all"] == {"rows": 3, "failures": 1, "failure_rate": 0.3333}


# --- one dict for the database, the file and the terminal --------------------------

def test_report_survives_a_json_round_trip_unchanged():
    report = build([
        record(1, machine_failure=True), record(2, rnf=True), record(3, product_id="L1"),
        temps(4, "300.0", "300.0"),
    ], rows_read=4)

    assert json.loads(json.dumps(report)) == report   # plain JSON types only, no tuple or Decimal


def test_a_run_with_no_row_gives_an_empty_report():
    report = build([], rows_read=2, rows_rejected=2)

    assert report["run"]["rows_passed"] == 0
    assert all(w["count"] == 0 for w in report["warnings"].values())
    assert report["failure_rate_by_machine"]["machines"] == []
    assert report["failure_rate_by_machine"]["total"]["all"] == {"rows": 0, "failures": 0, "failure_rate": None}


# --- terminal summary: printed from the dict, nothing recomputed ---------------------

def test_summary_prints_what_the_dict_says():
    # Numbers no record could produce: the summary can only have read them from here.
    report = {
        "warnings": {
            "failure_without_mode": {"count": 42, "sample_udis": [5, 6, 7, 8, 9, 10, 11]},
            "temp_diff_out_of_range": {"count": 0, "sample_udis": []},
        },
        "failure_rate_by_machine": {
            "split_udi": 5000, "drift_machine": 3,
            "machines": [
                {"machine_id": 3,
                 "all": {"rows": 8, "failures": 1, "failure_rate": 0.1234},
                 "first_half": {"rows": 8, "failures": 1, "failure_rate": 0.1234},
                 "second_half": {"rows": 0, "failures": 0, "failure_rate": None}},
            ],
            "total": {p: {"rows": 8, "failures": 1, "failure_rate": 0.1234} for p in ("all", "first_half", "second_half")},
        },
    }

    lines = format_summary(report).splitlines()

    assert lines == [
        "quality report (warnings only: these rows were loaded unchanged)",
        "  failure_without_mode           42  udi 5, 6, 7, 8, 9, ...",
        "  temp_diff_out_of_range          0",
        "failure rate by machine        udi<=5000  udi>5000       all",
        "  machine  3 (drift, ADR-003)     12.34%         -    12.34%",
        "  total                           12.34%    12.34%    12.34%",
    ]
