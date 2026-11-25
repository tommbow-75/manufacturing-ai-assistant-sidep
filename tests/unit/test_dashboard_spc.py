"""Spec for the dashboard's SPC numbers (D16): control limits, out-of-control points and Cpk.

Every expected value is worked out by hand from small series:

    baseline 8, 10, 12   mean 10, sample std (ddof=1) sqrt((4+0+4)/2) = 2
                         UCL = 10 + 3*2 = 16, LCL = 10 - 3*2 = 4

    capability of 8, 10, 12 against LSL 4, USL 22:
        Cp  = (22 - 4) / (6*2)              = 1.5
        Cpk = min(22 - 10, 10 - 4) / (3*2)  = 6 / 6 = 1.0   (the mean sits closer to LSL)

No rule looks at the order of the points (no "7 in a row": D16, ADR-003).
"""

import pytest

from dashboard.spc import capability, capability_verdict, control_limits, out_of_control


def test_control_limits_are_mean_plus_minus_three_sample_std_of_the_baseline():
    limits = control_limits([8.0, 10.0, 12.0])

    assert limits.center == pytest.approx(10.0)
    assert limits.sigma == pytest.approx(2.0)
    assert limits.ucl == pytest.approx(16.0)
    assert limits.lcl == pytest.approx(4.0)
    assert limits.n == 3


def test_control_limits_need_at_least_two_points():
    with pytest.raises(ValueError, match="at least 2"):
        control_limits([5.0])


def test_points_strictly_outside_the_limits_are_flagged_and_points_on_a_limit_are_not():
    limits = control_limits([8.0, 10.0, 12.0])  # 4 .. 16

    flags = out_of_control([10.0, 16.0, 16.1, 4.0, 3.9, -50.0], limits)

    assert flags == [False, False, True, False, True, True]


def test_each_point_is_judged_on_its_own_not_on_its_neighbours():
    limits = control_limits([8.0, 10.0, 12.0])
    # Seven points in a row above the center line: a run rule would alarm, D16 does not use one.
    series = [11.0, 12.0, 13.0, 14.0, 15.0, 15.5, 15.9]

    assert out_of_control(series, limits) == [False] * 7
    assert out_of_control(series[::-1], limits) == [False] * 7


def test_cp_and_cpk_of_an_off_centre_process():
    cap = capability([8.0, 10.0, 12.0], lsl=4.0, usl=22.0)

    assert cap.mean == pytest.approx(10.0)
    assert cap.sigma == pytest.approx(2.0)
    assert cap.cp == pytest.approx(1.5)
    assert cap.cpk == pytest.approx(1.0)


def test_cpk_equals_cp_when_the_process_is_centred_between_the_spec_limits():
    # mean 10, std 2; LSL 1, USL 19: both sides 9 away, Cp = 18/12 = 1.5, Cpk = 9/6 = 1.5
    cap = capability([8.0, 10.0, 12.0], lsl=1.0, usl=19.0)

    assert cap.cp == pytest.approx(1.5)
    assert cap.cpk == pytest.approx(1.5)


def test_cpk_is_negative_when_the_mean_is_outside_the_spec():
    # mean 10 above USL 9: Cpk = min(9 - 10, 10 - 0) / 6 = -1/6
    cap = capability([8.0, 10.0, 12.0], lsl=0.0, usl=9.0)

    assert cap.cpk == pytest.approx(-1 / 6)


@pytest.mark.parametrize(("cpk", "verdict"), [
    (1.5, "sufficient"), (1.33, "sufficient"), (1.329, "marginal"),
    (1.0, "marginal"), (0.999, "insufficient"), (-0.2, "insufficient"),
])
def test_capability_verdict_uses_the_1_33_and_1_0_rules_of_thumb(cpk, verdict):
    assert capability_verdict(cpk) == verdict


def test_capability_needs_lsl_below_usl():
    with pytest.raises(ValueError, match="lsl"):
        capability([8.0, 10.0, 12.0], lsl=9.0, usl=9.0)
