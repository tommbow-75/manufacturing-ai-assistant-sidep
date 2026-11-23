"""Spec for the feature-distribution baseline saved with the model (D21; read by ticket 08's PSI).

Bins: cut points are the 10%, 20%, ..., 90% quantiles of the training values, taken as
real data values (numpy "lower" method), duplicates dropped. Bins are right-closed:
(-inf, c1], (c1, c2], ..., (ck, +inf). Hand calculation for the values 1..10:
position of quantile q = 9q, rounded down -> 0, 1, ..., 8 -> cuts 1, 2, ..., 9;
each of the 10 bins then holds exactly one value -> proportion 0.1.
"""

import pandas as pd
import pytest

from ml.distribution import bin_proportions, feature_distribution


def test_cuts_are_the_decile_values_and_each_bin_holds_its_share():
    dist = feature_distribution(pd.DataFrame({"x": range(1, 11)}))

    assert dist["x"]["cuts"] == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert dist["x"]["proportions"] == pytest.approx([0.1] * 10)


def test_a_zero_one_column_gets_one_cut_per_value_and_an_empty_bin_above_the_maximum():
    # 7 zeros, 3 ones: deciles at positions 0..8 -> 0 (x7), 1, 1 -> cuts 0, 1.
    dist = feature_distribution(pd.DataFrame({"quality_type_H": [0] * 7 + [1] * 3}))

    assert dist["quality_type_H"]["cuts"] == [0, 1]
    assert dist["quality_type_H"]["proportions"] == pytest.approx([0.7, 0.3, 0.0])


def test_bins_are_right_closed_and_open_ended():
    # cuts 1, 2: bins (-inf, 1], (1, 2], (2, +inf)
    assert bin_proportions([0, 1, 1.5, 2, 2.5, 100], [1, 2]) == pytest.approx([2 / 6, 2 / 6, 2 / 6])


def test_proportions_sum_to_one_for_every_column():
    frame = pd.DataFrame({"a": [i * 0.37 % 5 for i in range(200)], "b": [i % 3 for i in range(200)]})

    for column in feature_distribution(frame).values():
        assert sum(column["proportions"]) == pytest.approx(1.0)
        assert len(column["proportions"]) == len(column["cuts"]) + 1


def test_same_data_gives_the_same_baseline():
    frame = pd.DataFrame({"a": [i * 0.37 % 5 for i in range(200)]})

    assert feature_distribution(frame) == feature_distribution(frame.copy())


def test_number_of_bins_is_configurable():
    dist = feature_distribution(pd.DataFrame({"x": range(1, 5)}), n_bins=4)

    # quartiles at positions 3 * 0.25, 0.5, 0.75 -> 0, 1, 2 -> values 1, 2, 3
    assert dist["x"]["cuts"] == [1, 2, 3]
    assert dist["x"]["proportions"] == pytest.approx([0.25] * 4)
