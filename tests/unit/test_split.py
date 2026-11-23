"""Spec for the development / final-test split (D17): stratified 80/20, seed 42, reproducible."""

import pandas as pd

from ml.data import split_dev_test

N_ROWS = 1000
FAILURE_UDIS = set(range(30, N_ROWS + 1, 30))  # 33 failures = 3.3%, close to AI4I's 3.39%


def dataset():
    return pd.DataFrame({
        "udi": range(1, N_ROWS + 1),
        "torque_nm": [40.0 + udi % 7 for udi in range(1, N_ROWS + 1)],
        "machine_failure": [int(udi in FAILURE_UDIS) for udi in range(1, N_ROWS + 1)],
    })


def udis(df):
    return set(df["udi"])


def test_split_is_80_20_and_the_two_sets_do_not_overlap():
    dev, test = split_dev_test(dataset())

    assert (len(dev), len(test)) == (800, 200)
    assert not udis(dev) & udis(test)
    assert udis(dev) | udis(test) == set(range(1, N_ROWS + 1))


def test_both_sets_keep_the_failure_rate():
    dev, test = split_dev_test(dataset())

    # 33 failures: 20% of them is 6.6, so the test set gets 7 and the dev set 26 (or 6 and 27).
    assert dev["machine_failure"].sum() + test["machine_failure"].sum() == 33
    assert test["machine_failure"].sum() in (6, 7)
    assert abs(dev["machine_failure"].mean() - test["machine_failure"].mean()) < 0.005


def test_same_input_gives_the_same_split():
    first_dev, first_test = split_dev_test(dataset())
    second_dev, second_test = split_dev_test(dataset())

    assert first_dev.equals(second_dev)
    assert first_test.equals(second_test)


def test_row_order_does_not_change_the_split():
    shuffled = dataset().sample(frac=1, random_state=7)
    reversed_rows = dataset().iloc[::-1]

    expected_test = udis(split_dev_test(dataset())[1])
    assert udis(split_dev_test(shuffled)[1]) == expected_test
    assert udis(split_dev_test(reversed_rows)[1]) == expected_test


def test_both_sets_come_back_sorted_by_udi_with_a_fresh_index():
    dev, test = split_dev_test(dataset().sample(frac=1, random_state=7))

    assert dev["udi"].is_monotonic_increasing and test["udi"].is_monotonic_increasing
    assert list(dev.index) == list(range(800)) and list(test.index) == list(range(200))


def test_the_seed_decides_the_split():
    assert udis(split_dev_test(dataset(), seed=1)[1]) != udis(split_dev_test(dataset())[1])
