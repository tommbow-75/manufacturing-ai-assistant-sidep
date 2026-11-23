"""Spec for the simulated columns (D3, ADR-003, docs/schema.md section 4)."""

from datetime import datetime

from etl.simulate import simulate_fields


def test_reading_ts_starts_at_2026_10_01_and_steps_one_minute_per_udi():
    assert simulate_fields(udi=1, machine_failure=False).reading_ts == datetime(2026, 10, 1, 0, 0)
    assert simulate_fields(udi=2, machine_failure=False).reading_ts == datetime(2026, 10, 1, 0, 1)
    # Last AI4I record: schema doc says 2026-10-07 22:39.
    assert simulate_fields(udi=10000, machine_failure=False).reading_ts == datetime(2026, 10, 7, 22, 39)


def _machine_ids(udis, failure=False):
    return {udi: simulate_fields(udi=udi, machine_failure=failure).machine_id for udi in udis}


def test_machine_id_is_between_1_and_10_and_uses_every_machine():
    ids = _machine_ids(range(1, 1001))
    assert set(ids.values()) == set(range(1, 11))


def test_machine_id_is_reproducible_across_calls():
    assert _machine_ids(range(1, 201)) == _machine_ids(range(1, 201))


def test_removing_or_reordering_rows_does_not_change_other_rows_machine_id():
    full = _machine_ids(range(1, 201))
    without_udi_50 = _machine_ids([u for u in range(1, 201) if u != 50])
    reversed_order = _machine_ids(reversed(range(1, 201)))
    assert without_udi_50 == {u: m for u, m in full.items() if u != 50}
    assert reversed_order == full


def _share_of_machine_3(udis, failure):
    ids = _machine_ids(udis, failure=failure).values()
    return sum(1 for m in ids if m == 3) / len(ids)


def test_failures_in_first_half_are_spread_evenly():
    # Uniform over 10 machines -> about 10% land on machine 3.
    assert 0.07 < _share_of_machine_3(range(1, 5001), failure=True) < 0.13


def test_late_failures_drift_toward_machine_3():
    # udi 9001-10000: p ~= 0.4 * 0.9 = 0.36, plus 10% of the rest -> about 42%.
    assert 0.35 < _share_of_machine_3(range(9001, 10001), failure=True) < 0.50


def test_late_non_failures_stay_evenly_spread():
    assert 0.07 < _share_of_machine_3(range(9001, 10001), failure=False) < 0.13
