"""Spec for choosing the alarm threshold (D13, ADR-006): expected cost, and precision floor as the control.

Rule: a reading raises an alarm when its failure probability >= threshold.
Cost of a threshold = fn_cost * FN + fp_cost * FP (in units of one false alarm);
expected cost = that total / number of readings.

Every expected number below was worked out by hand on these 6 readings:

    y     = [1,   1,   1,   0,   0,    0   ]
    proba = [0.8, 0.3, 0.1, 0.6, 0.25, 0.05]

    threshold  alarms (proba >= t)         TP FP FN TN   cost 10:1     cost 1:1
    0.1        0.8 0.3 0.1 | 0.6 0.25       3  2  0  1   0*10+2 =  2   2
    0.3        0.8 0.3     | 0.6            2  1  1  2   1*10+1 = 11   2
    0.5        0.8         | 0.6            1  1  2  2   2*10+1 = 21   3
    0.7        0.8                          1  0  2  3   2*10+0 = 20   2
    0.9        (none)                       0  0  3  3   3*10+0 = 30   3
"""

import pytest

from ml.threshold import alarm_summary, cost_curve, min_cost_threshold, precision_floor_threshold

Y = [1, 1, 1, 0, 0, 0]
PROBA = [0.8, 0.3, 0.1, 0.6, 0.25, 0.05]
THRESHOLDS = [0.1, 0.3, 0.5, 0.7, 0.9]


def rows_by_threshold(curve):
    return {row["threshold"]: row for row in curve}


def test_cost_curve_counts_the_confusion_matrix_at_every_threshold():
    curve = rows_by_threshold(cost_curve(Y, PROBA, fn_cost=10, thresholds=THRESHOLDS))

    assert [(t, curve[t]["tp"], curve[t]["fp"], curve[t]["fn"], curve[t]["tn"]) for t in THRESHOLDS] == [
        (0.1, 3, 2, 0, 1),
        (0.3, 2, 1, 1, 2),
        (0.5, 1, 1, 2, 2),
        (0.7, 1, 0, 2, 3),
        (0.9, 0, 0, 3, 3),
    ]


def test_cost_is_fn_cost_times_misses_plus_fp_cost_times_false_alarms():
    curve = rows_by_threshold(cost_curve(Y, PROBA, fn_cost=10, thresholds=THRESHOLDS))

    assert [curve[t]["cost"] for t in THRESHOLDS] == [2, 11, 21, 20, 30]
    assert curve[0.3]["expected_cost"] == pytest.approx(11 / 6)


def test_fp_cost_scales_the_false_alarms():
    curve = rows_by_threshold(cost_curve(Y, PROBA, fn_cost=10, fp_cost=2, thresholds=THRESHOLDS))

    assert curve[0.1]["cost"] == 4  # 0 * 10 + 2 * 2
    assert curve[0.5]["cost"] == 22  # 2 * 10 + 1 * 2


def test_cost_curve_reports_recall_and_precision():
    curve = rows_by_threshold(cost_curve(Y, PROBA, fn_cost=10, thresholds=THRESHOLDS))

    assert curve[0.3]["recall"] == pytest.approx(2 / 3)
    assert curve[0.3]["precision"] == pytest.approx(2 / 3)
    assert curve[0.1]["precision"] == pytest.approx(3 / 5)
    # No alarm at all: nothing caught, and precision is reported as 0 (no alarm to be right about).
    assert (curve[0.9]["recall"], curve[0.9]["precision"]) == (0.0, 0.0)


def test_a_probability_equal_to_the_threshold_raises_an_alarm():
    curve = rows_by_threshold(cost_curve(Y, PROBA, fn_cost=10, thresholds=[0.3]))

    assert curve[0.3]["tp"] == 2  # 0.8 and exactly 0.3


def test_min_cost_threshold_picks_the_cheapest():
    best = min_cost_threshold(Y, PROBA, fn_cost=10, thresholds=THRESHOLDS)

    assert (best["threshold"], best["cost"], best["fn"], best["fp"]) == (0.1, 2, 0, 2)


def test_min_cost_tie_goes_to_fewer_missed_failures():
    # At 1:1, thresholds 0.1 (FN 0, FP 2), 0.3 (FN 1, FP 1) and 0.7 (FN 2, FP 0) all cost 2.
    best = min_cost_threshold(Y, PROBA, fn_cost=1, thresholds=THRESHOLDS)

    assert (best["threshold"], best["cost"], best["fn"]) == (0.1, 2, 0)


def test_min_cost_tie_with_the_same_confusion_matrix_goes_to_the_lower_threshold():
    # 0.7 and 0.75 both alarm on 0.8 only: identical matrices, identical cost.
    best = min_cost_threshold(Y, PROBA, fn_cost=10, thresholds=[0.75, 0.7, 0.9])

    assert (best["threshold"], best["cost"]) == (0.7, 20)


def test_precision_floor_takes_the_highest_recall_among_thresholds_meeting_the_floor():
    # Precision by threshold: 0.1 -> 3/5 = 0.6, 0.3 -> 2/3, 0.5 -> 1/2, 0.7 -> 1/1, 0.9 -> no alarm.
    # Floor 0.65: 0.3 (recall 2/3) and 0.7 (recall 1/3) qualify -> 0.3.
    best = precision_floor_threshold(Y, PROBA, min_precision=0.65, thresholds=THRESHOLDS)

    assert (best["threshold"], best["tp"], best["fp"]) == (0.3, 2, 1)


def test_precision_floor_is_inclusive():
    # 0.1 has precision exactly 0.6 and recall 1.
    best = precision_floor_threshold(Y, PROBA, min_precision=0.6, thresholds=THRESHOLDS)

    assert best["threshold"] == 0.1


def test_precision_floor_tie_on_recall_goes_to_fewer_false_alarms():
    # 0.5 (TP 1, FP 1, precision 0.5) and 0.7 (TP 1, FP 0, precision 1) both have recall 1/3.
    best = precision_floor_threshold(Y, PROBA, min_precision=0.5, thresholds=[0.5, 0.7])

    assert (best["threshold"], best["fp"]) == (0.7, 0)


def test_precision_floor_returns_none_when_no_threshold_reaches_it():
    # The only threshold with precision 1 is 0.7; a threshold with no alarm never qualifies.
    assert precision_floor_threshold(Y, PROBA, min_precision=0.9, thresholds=[0.1, 0.5, 0.9]) is None


def test_precision_floor_reports_the_cost_at_the_given_ratio():
    best = precision_floor_threshold(Y, PROBA, min_precision=0.65, thresholds=THRESHOLDS, fn_cost=10)

    assert best["cost"] == 11


def test_alarm_summary_scores_fixed_alarms_without_a_threshold():
    # For rules that only say alarm / no alarm (the SPC +-3 sigma control): alarms on rows 1, 4.
    summary = alarm_summary(Y, [1, 0, 0, 1, 0, 0], fn_cost=10)

    assert (summary["tp"], summary["fp"], summary["fn"], summary["tn"]) == (1, 1, 2, 2)
    assert summary["cost"] == 21
    assert summary["recall"] == pytest.approx(1 / 3)
    assert summary["precision"] == pytest.approx(1 / 2)


def test_rejects_mismatched_lengths_and_non_positive_costs():
    with pytest.raises(ValueError):
        cost_curve(Y, PROBA[:5], fn_cost=10, thresholds=THRESHOLDS)
    with pytest.raises(ValueError):
        cost_curve(Y, PROBA, fn_cost=0, thresholds=THRESHOLDS)
    with pytest.raises(ValueError):
        precision_floor_threshold(Y, PROBA, min_precision=0, thresholds=THRESHOLDS)
