"""Spec for the SPC +-3 sigma control (D16): alarm when any raw sensor reading leaves mean +- 3 sigma.

Control limits come from the NORMAL training rows only (machine_failure = 0), with the
sample standard deviation (ddof = 1). Hand calculation for the three normal rows below:

    column                values           mean   std (ddof=1)                     limits
    air_temp_k            298, 300, 302    300    sqrt((4+0+4)/2) = 2              294 .. 306
    process_temp_k        308, 310, 312    310    2                                304 .. 316
    rotational_speed_rpm  1400,1500,1600   1500   sqrt((1e4+0+1e4)/2) = 100        1200 .. 1800
    torque_nm             30, 40, 50       40     10                               10 .. 70
    tool_wear_min         0, 100, 200      100    100                              -200 .. 400

The fourth training row is a failure with extreme readings; it must not move the limits
(with it, the air temperature mean would be 325 and 306.1 K would look normal).
No rule depends on the order of the rows (no run rules: D16).
"""

import pandas as pd
import pytest

from ml.spc import SigmaRule

CENTER = {
    "quality_type": "L", "air_temp_k": 300.0, "process_temp_k": 310.0,
    "rotational_speed_rpm": 1500, "torque_nm": 40.0, "tool_wear_min": 100,
}
TRAIN = pd.DataFrame([
    {"quality_type": "L", "air_temp_k": 298.0, "process_temp_k": 308.0, "rotational_speed_rpm": 1400, "torque_nm": 30.0, "tool_wear_min": 0},
    {"quality_type": "M", "air_temp_k": 300.0, "process_temp_k": 310.0, "rotational_speed_rpm": 1500, "torque_nm": 40.0, "tool_wear_min": 100},
    {"quality_type": "H", "air_temp_k": 302.0, "process_temp_k": 312.0, "rotational_speed_rpm": 1600, "torque_nm": 50.0, "tool_wear_min": 200},
    {"quality_type": "L", "air_temp_k": 400.0, "process_temp_k": 420.0, "rotational_speed_rpm": 3000, "torque_nm": 90.0, "tool_wear_min": 250},
])
TRAIN_Y = [0, 0, 0, 1]


def fitted():
    return SigmaRule().fit(TRAIN, TRAIN_Y)


def reading(**changes):
    return {**CENTER, **changes}


def test_limits_are_mean_plus_minus_three_sample_std_of_the_normal_rows():
    limits = fitted().limits_

    assert limits["air_temp_k"] == pytest.approx((294.0, 306.0))
    assert limits["process_temp_k"] == pytest.approx((304.0, 316.0))
    assert limits["rotational_speed_rpm"] == pytest.approx((1200.0, 1800.0))
    assert limits["torque_nm"] == pytest.approx((10.0, 70.0))
    assert limits["tool_wear_min"] == pytest.approx((-200.0, 400.0))
    assert "quality_type" not in limits  # categorical, no control limits


def test_any_single_column_outside_its_limits_raises_an_alarm():
    rows = pd.DataFrame([
        reading(),                               # everything at the center line
        reading(air_temp_k=306.1),               # above 306
        reading(torque_nm=9.9),                  # below 10
        reading(rotational_speed_rpm=1801),      # above 1800
        reading(air_temp_k=305.9, torque_nm=69.9, rotational_speed_rpm=1201),  # close, but all inside
    ])

    assert list(fitted().predict(rows)) == [0, 1, 1, 1, 0]


def test_a_reading_exactly_on_a_limit_is_in_control():
    rows = pd.DataFrame([reading(air_temp_k=306.0), reading(torque_nm=10.0)])

    assert list(fitted().predict(rows)) == [0, 0]


def test_each_row_is_judged_on_its_own_not_on_its_neighbours():
    rows = pd.DataFrame([reading(), reading(air_temp_k=306.1), reading()])

    forward = list(fitted().predict(rows))
    backward = list(fitted().predict(rows.iloc[::-1]))

    assert forward == [0, 1, 0]
    assert backward == forward[::-1]


def test_needs_normal_rows_to_estimate_the_limits():
    with pytest.raises(ValueError):
        SigmaRule().fit(TRAIN.iloc[[3]], [1])
