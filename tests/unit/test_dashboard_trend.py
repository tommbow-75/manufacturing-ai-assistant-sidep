"""Spec for "machine 3 vs the other machines" on the failure-rate trend (ADR-003).

The other machines are pooled (all their failures / all their readings), not an average
of their rates: a machine with few readings in a bucket must not weigh as much as one
with many. Hand calculation for day 1 below: machines 1 and 2 together have 1 failure in
2 + 3 = 5 readings = 0.2, while the mean of their rates would be (0.5 + 0) / 2 = 0.25.
"""

from datetime import datetime

import pandas as pd
import pytest

from dashboard.data import machine_vs_rest

DAY1, DAY2 = datetime(2026, 10, 1), datetime(2026, 10, 2)
TREND = pd.DataFrame([
    # bucket_start, machine_id, readings, failures
    (DAY1, 1, 2, 1),
    (DAY1, 2, 3, 0),
    (DAY1, 3, 1, 0),
    (DAY2, 1, 1, 0),
    (DAY2, 2, 2, 0),
    (DAY2, 3, 4, 3),
], columns=["bucket_start", "machine_id", "readings", "failures"])


def test_the_focus_machine_against_the_pooled_rate_of_all_other_machines():
    out = machine_vs_rest(TREND, focus=3)

    rows = [tuple(r) for r in out[["bucket_start", "group", "readings", "failures"]].itertuples(index=False)]
    assert rows == [
        (DAY1, "focus", 1, 0),
        (DAY1, "rest", 5, 1),
        (DAY2, "focus", 4, 3),
        (DAY2, "rest", 3, 0),
    ]
    assert out["failure_rate"].tolist() == pytest.approx([0.0, 0.2, 0.75, 0.0])
