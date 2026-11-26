"""Population Stability Index (PSI): has the input the model sees moved away from training? (D21)

    psi(expected, actual)                       two lists of bin proportions -> one number
    compare(baseline, values, min_samples=200)  baseline {"cuts", "proportions"} + live values
                                                -> {"psi", "level", "samples"}
    drift_report(pipeline, metadata, logged, min_samples=200)
                                                compare() for each model feature and the
                                                probability (what GET /metrics returns)

PSI = sum over bins of (actual - expected) * ln(actual / expected).

Levels, the thresholds commonly used in credit-risk model monitoring (rules of thumb,
not statistical tests; see docs/interview-notes.md M2-4):
    PSI < 0.1           stable   (穩定)
    0.1 <= PSI <= 0.25  watch    (注意)
    PSI > 0.25          alert    (警示)
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence

import pandas as pd

from ml.distribution import bin_proportions
from ml.features import RAW_COLUMNS

WATCH_FROM = 0.1   # PSI >= 0.1: watch
ALERT_ABOVE = 0.25  # PSI > 0.25: alert
# Levels from best to worst. Two more say why there is no PSI: too few live values
# (DRIFT_MIN_SAMPLES, common/config.py), or no baseline in the model metadata.
LEVELS = ("stable", "watch", "alert")
INSUFFICIENT_DATA = "insufficient_data"
NO_BASELINE = "no_baseline"

# Stands in for a proportion of 0, so ln() stays finite. A bin that training never
# reached but 10% of the live values reach then adds about 0.69 on its own (an alert):
# live values outside the training range are exactly what drift monitoring must flag.
# The value is a convention; with 1e-6 the same bin would add about 1.15.
EPSILON = 1e-4


def psi(expected: Sequence[float], actual: Sequence[float]) -> float:
    """PSI between two lists of bin proportions, bin by bin.

    A proportion of 0 (on either side) is replaced by EPSILON first: ln(a / 0) is
    infinite, yet "training never reached this bin, live data does" must be a large,
    finite number. A bin empty on both sides adds 0.
    """
    if len(expected) != len(actual):
        raise ValueError(f"expected and actual need the same number of bins, got {len(expected)} and {len(actual)}")
    total = 0.0
    for e, a in zip(expected, actual):
        e, a = max(e, EPSILON), max(a, EPSILON)
        total += (a - e) * math.log(a / e)
    return total


def drift_level(value: float) -> str:
    """stable below 0.1, watch from 0.1 to 0.25 (both included), alert above 0.25."""
    if value > ALERT_ABOVE:
        return "alert"
    if value >= WATCH_FROM:
        return "watch"
    return "stable"


def compare(baseline: Mapping | None, values: Iterable[float], *, min_samples: int) -> dict:
    """PSI of `values` against a baseline {"cuts": [...], "proportions": [...]} from the model
    metadata (ml.distribution.feature_distribution), binned exactly like the baseline.

    Returns {"psi": float | None, "level": str, "samples": int}. psi is None, with level
    insufficient_data, when there are fewer than `min_samples` values, and with level
    no_baseline when `baseline` is None.
    """
    values = list(values)
    result = {"psi": None, "level": NO_BASELINE, "samples": len(values)}
    if baseline is None:
        return result
    if len(values) < min_samples or not values:
        return {**result, "level": INSUFFICIENT_DATA}
    value = psi(baseline["proportions"], bin_proportions(values, baseline["cuts"]))
    return {**result, "psi": value, "level": drift_level(value)}


def overall_level(levels: Iterable[str]) -> str:
    """The worst of stable / watch / alert among `levels`. Items without a PSI do not count,
    unless none has one: then insufficient_data if any item lacked samples, else no_baseline."""
    levels = list(levels)
    computed = [LEVELS.index(level) for level in levels if level in LEVELS]
    if computed:
        return LEVELS[max(computed)]
    return INSUFFICIENT_DATA if INSUFFICIENT_DATA in levels else NO_BASELINE


def drift_report(pipeline, metadata: Mapping, logged: Sequence[Mapping], *, min_samples: int) -> list[dict]:
    """One compare() result per model feature, then one for the predicted probability.

    `logged` are logged predictions: the raw reading columns (ml.features.RAW_COLUMNS) plus
    failure_probability. The features are recomputed with the Pipeline's own feature step,
    the step whose output the baseline in `metadata["feature_distribution"]` describes, so
    live and training values are the same 11 numbers the model sees.
    """
    feature_step = pipeline.named_steps["features"]
    names = [str(n) for n in feature_step.get_feature_names_out()]
    baseline = metadata.get("feature_distribution") or {}
    feature_baselines = baseline.get("features") or {}
    if logged:
        raw = pd.DataFrame(list(logged), columns=[*RAW_COLUMNS, "failure_probability"])
        features = feature_step.transform(raw[RAW_COLUMNS])
        columns = {name: features[name].to_numpy(dtype=float) for name in names}
        probabilities = raw["failure_probability"].to_numpy(dtype=float)
    else:
        columns = {name: [] for name in names}
        probabilities = []
    items = [
        {"name": name, "kind": "feature", **compare(feature_baselines.get(name), columns[name], min_samples=min_samples)}
        for name in names
    ]
    items.append({"name": "failure_probability", "kind": "prediction",
                  **compare(baseline.get("failure_probability"), probabilities, min_samples=min_samples)})
    return items
