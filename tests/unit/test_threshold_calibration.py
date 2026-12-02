"""Spec for the minimum-score calibration of search_sop (D33): a pure function.

    suggest_threshold(positive, negative, min_recall=0.95) -> ThresholdSuggestion

positive: for each evaluation question, the best score of a chunk of its correct document.
negative: for each off-topic question, the best score of any chunk.
A chunk is kept when score >= threshold. The rule: keep at least min_recall of the positives,
and among such thresholds reject as many negatives as possible; place the threshold halfway
between that positive score and the next lower score seen, so neither side sits on the edge.
Every expected value below is worked by hand from the listed scores.
"""

import pytest

from rag.calibration import suggest_threshold


def test_separated_scores_get_the_midpoint_between_the_worst_positive_and_best_negative():
    # 4 positives, 0.95 x 4 = 3.8 -> keep at least 4 -> the strictest threshold keeping all is
    # the lowest positive 0.66; the next lower score is the best negative 0.52;
    # threshold = (0.66 + 0.52) / 2 = 0.59: all positives kept, all negatives rejected.
    s = suggest_threshold([0.82, 0.75, 0.70, 0.66], [0.40, 0.52, 0.31])
    assert s.threshold == pytest.approx(0.59)
    assert (s.positives_kept, s.n_positive, s.negatives_rejected, s.n_negative) == (4, 4, 3, 3)
    assert (s.recall, s.rejection) == (1.0, 1.0)
    assert s.separable is True
    assert (s.dropped_positives, s.passed_negatives) == ((), ())


POSITIVE = [0.80, 0.78, 0.75, 0.72, 0.70, 0.68, 0.65, 0.62, 0.58, 0.45]
NEGATIVE = [0.30, 0.42, 0.50, 0.55, 0.63]


def test_overlap_with_ninety_percent_recall_drops_the_lowest_positive():
    # 0.9 x 10 = 9 positives must stay -> the 9th highest positive is 0.58; the next lower
    # score is the negative 0.55 -> threshold (0.58 + 0.55) / 2 = 0.565.
    # Kept: 9 of 10 positives (0.45, index 9, is dropped).
    # Rejected: negatives below 0.565 = 0.30, 0.42, 0.50, 0.55 -> 4 of 5 (0.63, index 4, passes).
    s = suggest_threshold(POSITIVE, NEGATIVE, min_recall=0.9)
    assert s.threshold == pytest.approx(0.565)
    assert (s.positives_kept, s.negatives_rejected) == (9, 4)
    assert (s.recall, s.rejection) == (0.9, 0.8)
    assert s.separable is False
    assert (s.dropped_positives, s.passed_negatives) == ((9,), (4,))


def test_overlap_with_ninety_five_percent_recall_keeps_every_positive_but_rejects_fewer():
    # 0.95 x 10 = 9.5 -> 10 must stay -> lowest positive 0.45; next lower score 0.42 (negative)
    # -> threshold 0.435; rejected: 0.30, 0.42 -> 2 of 5. A stricter recall costs rejection.
    s = suggest_threshold(POSITIVE, NEGATIVE)
    assert s.threshold == pytest.approx(0.435)
    assert (s.positives_kept, s.negatives_rejected) == (10, 2)
    assert s.passed_negatives == (2, 3, 4)


def test_a_negative_tied_with_the_kept_positive_passes_the_threshold():
    # keep both positives -> 0.5; the negative 0.5 cannot be rejected without dropping that
    # positive; next lower score 0.2 -> threshold 0.35; negatives rejected: only 0.2.
    s = suggest_threshold([0.6, 0.5], [0.5, 0.2], min_recall=1.0)
    assert s.threshold == pytest.approx(0.35)
    assert (s.negatives_rejected, s.passed_negatives) == (1, (0,))


def test_negatives_all_above_the_positives_cannot_be_rejected():
    # nothing lies below the lowest positive 0.3 -> threshold = 0.3 itself, rejects nothing
    s = suggest_threshold([0.3, 0.5], [0.6, 0.7], min_recall=1.0)
    assert s.threshold == pytest.approx(0.3)
    assert (s.negatives_rejected, s.rejection, s.separable) == (0, 0.0, False)


@pytest.mark.parametrize("positive, negative, message", [
    ([], [0.1], "正例"),
    ([0.5], [], "負例"),
])
def test_both_kinds_of_scores_are_needed(positive, negative, message):
    with pytest.raises(ValueError, match=message):
        suggest_threshold(positive, negative)


@pytest.mark.parametrize("min_recall", [0.0, -0.1, 1.01])
def test_min_recall_must_be_a_share_above_zero(min_recall):
    with pytest.raises(ValueError, match="min_recall"):
        suggest_threshold([0.5], [0.1], min_recall=min_recall)


def test_the_value_to_copy_is_the_shortest_rounding_that_decides_the_same():
    # (0.66 + 0.52) / 2 = 0.59: two decimals already lie between 0.52 and 0.66
    s = suggest_threshold([0.82, 0.75, 0.70, 0.66], [0.40, 0.52, 0.31])
    assert (s.rounded, s.decimals) == (0.59, 2)


def test_close_scores_need_more_decimals():
    # keep both -> 0.238091; next lower 0.238002 -> midpoint 0.2380465. Rounded to 2, 3 or 4
    # decimals (0.24, 0.238, 0.2380) it would fall outside (0.238002, 0.238091] and change
    # which question is kept; 5 decimals, 0.23805, stays inside.
    s = suggest_threshold([0.238091, 0.4], [0.238002], min_recall=1.0)
    assert (s.rounded, s.decimals) == (0.23805, 5)
    assert s.negatives_rejected == 1
