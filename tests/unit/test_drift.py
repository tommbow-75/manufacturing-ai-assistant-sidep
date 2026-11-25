"""Spec for drift detection with PSI (D21): baseline bins + live values -> PSI and a level.

PSI = sum over bins of (actual - expected) * ln(actual / expected), both as proportions.
Every expected number below is worked out by hand in the comment next to it.
"""

import pytest

from ml.drift import compare, drift_level, overall_level, psi


def test_psi_of_a_hand_worked_example():
    # (0.50 - 0.25) * ln(0.50 / 0.25) = 0.25 * 0.693147 = 0.173287
    # (0.25 - 0.25) * ln(1)                               = 0
    # (0.25 - 0.50) * ln(0.25 / 0.50) = -0.25 * -0.693147 = 0.173287
    assert psi([0.25, 0.25, 0.5], [0.5, 0.25, 0.25]) == pytest.approx(0.346574, abs=1e-6)


def test_identical_proportions_give_exactly_zero():
    assert psi([0.1] * 10, [0.1] * 10) == 0


def test_an_empty_baseline_bin_uses_epsilon_instead_of_dividing_by_zero():
    # The training data never reached the last bin (expected 0), live data put 10% there.
    # With epsilon 0.0001 in place of 0:
    # (0.4 - 0.5)     * ln(0.4 / 0.5)       = -0.1 * -0.223144   = 0.022314
    # (0.1 - 0.0001)  * ln(0.1 / 0.0001)    = 0.0999 * 6.907755  = 0.690085
    assert psi([0.5, 0.5, 0.0], [0.5, 0.4, 0.1]) == pytest.approx(0.712399, abs=1e-6)


def test_an_empty_live_bin_uses_epsilon_too():
    # (1.0 - 0.5)    * ln(1.0 / 0.5)        = 0.5 * 0.693147     = 0.346574
    # (0.0001 - 0.5) * ln(0.0001 / 0.5)     = -0.4999 * -8.517193 = 4.257745
    assert psi([0.5, 0.5], [1.0, 0.0]) == pytest.approx(4.604319, abs=1e-6)


def test_a_bin_empty_on_both_sides_adds_nothing():
    # quality_type_L: the bin above 1 is empty in training and live alike.
    assert psi([0.4, 0.6, 0.0], [0.4, 0.6, 0.0]) == 0


def test_bin_lists_of_different_lengths_are_refused():
    with pytest.raises(ValueError, match="same number of bins"):
        psi([0.5, 0.5], [0.2, 0.3, 0.5])


# --- levels: < 0.1 stable, 0.1 to 0.25 watch, > 0.25 alert ---------------------------


@pytest.mark.parametrize("value, level", [
    (0.0, "stable"), (0.0999, "stable"), (0.1, "watch"), (0.25, "watch"), (0.2501, "alert"), (6.9, "alert"),
])
def test_levels_follow_the_usual_psi_rule_of_thumb(value, level):
    assert drift_level(value) == level


# --- compare: baseline bins + live values ---------------------------------------------

QUARTERS = {"cuts": [10, 20, 30], "proportions": [0.25, 0.25, 0.25, 0.25]}


def test_live_values_are_binned_right_closed_like_the_baseline():
    # cuts [1, 2] -> bins (-inf, 1], (1, 2], (2, +inf). A value equal to a cut belongs to the
    # bin it closes: 1 -> first, 2 and 2 -> second, 3 -> third = [0.25, 0.5, 0.25], PSI 0.
    # Left-closed bins would give [0, 0.25, 0.75] and an alert.
    baseline = {"cuts": [1, 2], "proportions": [0.25, 0.5, 0.25]}
    assert compare(baseline, [1, 2, 2, 3], min_samples=4) == {"psi": 0.0, "level": "stable", "samples": 4}


def test_values_spread_like_the_baseline_are_stable():
    # Two values in each quarter: [0.25, 0.25, 0.25, 0.25] exactly.
    result = compare(QUARTERS, [5, 10, 11, 20, 21, 30, 31, 99], min_samples=8)
    assert result == {"psi": 0.0, "level": "stable", "samples": 8}


def test_all_values_above_the_training_range_is_an_alert():
    # actual [0, 0, 0, 1]; empty bins count as 0.0001:
    # 3 * (0.0001 - 0.25) * ln(0.0001 / 0.25) = 3 * -0.2499 * -7.824046 = 5.865687
    #     (1 - 0.25)      * ln(1 / 0.25)      = 0.75 * 1.386294       = 1.039721
    result = compare(QUARTERS, [31, 40, 50, 60], min_samples=4)
    assert result["psi"] == pytest.approx(6.905408, abs=1e-6)
    assert (result["level"], result["samples"]) == ("alert", 4)


def test_a_moderate_shift_is_a_watch():
    # 8 values: 1, 3, 2, 2 per quarter = [0.125, 0.375, 0.25, 0.25]
    # (0.125 - 0.25) * ln(0.125 / 0.25) = -0.125 * -0.693147 = 0.086643
    # (0.375 - 0.25) * ln(0.375 / 0.25) =  0.125 *  0.405465 = 0.050683
    result = compare(QUARTERS, [5, 15, 15, 15, 25, 25, 35, 35], min_samples=8)
    assert result["psi"] == pytest.approx(0.137327, abs=1e-6)
    assert result["level"] == "watch"


def test_too_few_values_report_insufficient_data_instead_of_a_number():
    # 3 values could only fill 3 of 4 bins: any PSI would mostly measure the small sample.
    assert compare(QUARTERS, [31, 40, 50], min_samples=4) == {"psi": None, "level": "insufficient_data", "samples": 3}


def test_no_values_at_all_is_insufficient_data_too():
    assert compare(QUARTERS, [], min_samples=4) == {"psi": None, "level": "insufficient_data", "samples": 0}


def test_a_feature_without_baseline_is_reported_as_such_not_a_crash():
    # An older model whose metadata has no baseline for this item.
    assert compare(None, [1, 2, 3, 4], min_samples=4) == {"psi": None, "level": "no_baseline", "samples": 4}


@pytest.mark.parametrize("levels, overall", [
    (["stable", "stable"], "stable"),
    (["stable", "watch", "stable"], "watch"),
    (["watch", "alert", "stable"], "alert"),
    (["stable", "no_baseline"], "stable"),
    (["insufficient_data", "insufficient_data", "no_baseline"], "insufficient_data"),
    (["no_baseline"], "no_baseline"),
])
def test_the_overall_level_is_the_worst_level_that_was_computed(levels, overall):
    assert overall_level(levels) == overall
