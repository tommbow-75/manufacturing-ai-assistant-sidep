"""SPC numbers for the dashboard (D16): control limits, out-of-control points, Cp / Cpk.

    limits = control_limits(baseline_power)          # center +- 3 sigma of the baseline period
    out_of_control(power, limits)                    # [bool, ...]: strictly outside the limits
    cap = capability(power, lsl=3500, usl=9000)      # mean, sigma, Cp, Cpk
    capability_verdict(cap.cpk)                      # "sufficient" / "marginal" / "insufficient"

Pure functions on plain numbers: no database, no Streamlit, so every number on the SPC
section can be checked by hand (tests/unit/test_dashboard_spc.py).

Choices (docs/interview-notes.md M2-5):
- sigma is the SAMPLE standard deviation (ddof = 1) of the baseline, like the SPC control
  of ticket 06 (ml.spc.SigmaRule), not the I-MR chart's moving range (MR-bar / 1.128).
  A moving range is computed from neighbouring points, i.e. from the time order, and the
  time order of AI4I is simulated (ADR-003). On these readings the two agree anyway
  (power, all 10,000 readings: 1,067 W vs 1,057 W) because consecutive readings are
  independent.
- The baseline (phase I) is chosen by the caller: the dashboard uses the first three days
  of the selected machine(s), before the simulated machine-3 scenario starts, and judges
  every point against those fixed limits (phase II).
- Each point is judged on its own. No run rules ("7 points in a row on one side", trends):
  they depend on the time order, which D16 excludes.
- Cp / Cpk use the mean and sample standard deviation of the points given. Strictly, a
  capability computed with the overall standard deviation is what Minitab calls Ppk; with
  independent readings the within and overall sigma are the same, so the dashboard keeps
  the name D16 uses, Cpk.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

SIGMAS = 3.0
CPK_SUFFICIENT = 1.33  # the usual minimum for an existing process
CPK_MARGINAL = 1.0     # below this the process cannot hold the spec even when centred


@dataclass(frozen=True)
class ControlLimits:
    center: float
    sigma: float
    lcl: float
    ucl: float
    n: int  # baseline points the limits were estimated from


@dataclass(frozen=True)
class Capability:
    mean: float
    sigma: float
    cp: float   # spec width / process width: what the process could do if centred
    cpk: float  # distance to the NEARER spec limit / 3 sigma: what it does where it is
    n: int


def control_limits(baseline: Sequence[float], sigmas: float = SIGMAS) -> ControlLimits:
    """Center line = mean of the baseline; UCL / LCL = mean +- sigmas * sample std."""
    values = [float(v) for v in baseline]
    if len(values) < 2:
        raise ValueError(f"need at least 2 baseline points to estimate control limits, got {len(values)}")
    center = statistics.fmean(values)
    sigma = statistics.stdev(values)  # ddof = 1
    return ControlLimits(center=center, sigma=sigma, lcl=center - sigmas * sigma,
                         ucl=center + sigmas * sigma, n=len(values))


def out_of_control(values: Sequence[float], limits: ControlLimits) -> list[bool]:
    """True for each point strictly above UCL or below LCL; a point on a limit is in control."""
    return [v > limits.ucl or v < limits.lcl for v in values]


def capability(values: Sequence[float], lsl: float, usl: float) -> Capability:
    """Cp = (USL - LSL) / 6 sigma; Cpk = min(USL - mean, mean - LSL) / 3 sigma."""
    if not lsl < usl:
        raise ValueError(f"lsl must be below usl, got lsl={lsl}, usl={usl}")
    values = [float(v) for v in values]
    if len(values) < 2:
        raise ValueError(f"need at least 2 points to estimate capability, got {len(values)}")
    mean = statistics.fmean(values)
    sigma = statistics.stdev(values)
    if sigma == 0:
        raise ValueError("all points are equal: the standard deviation is 0, Cp / Cpk are undefined")
    return Capability(mean=mean, sigma=sigma, cp=(usl - lsl) / (6 * sigma),
                      cpk=min(usl - mean, mean - lsl) / (3 * sigma), n=len(values))


def capability_verdict(cpk: float) -> str:
    """Rule of thumb: >= 1.33 sufficient, 1.0 - 1.33 marginal, < 1.0 insufficient."""
    if cpk >= CPK_SUFFICIENT:
        return "sufficient"
    if cpk >= CPK_MARGINAL:
        return "marginal"
    return "insufficient"
