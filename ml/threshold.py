"""Choosing the alarm threshold (D13, ADR-006): pure functions, no model involved.

Picking a model and picking a threshold are two separate questions. PR-AUC (ml/evaluate.py)
scores how well a model ranks the readings and does not depend on any threshold. Here the
ranking is fixed and we only decide where to cut it.

Rule everywhere: a reading raises an alarm when its failure probability >= threshold.

Cost of a threshold = fn_cost * FN + fp_cost * FP, in units of "one false alarm" when
fp_cost = 1. A missed failure (FN) costs fn_cost false alarms (10 by default: D13).
Expected cost = that total / number of readings (the average cost per prediction).

Ties are broken the same way in both rules, so the choice never depends on list order:
  1. fewer missed failures (FN) first: misses are the expensive error;
  2. then fewer false alarms (FP);
  3. then the lower threshold (identical confusion matrices: the plateau's lower edge).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

# Candidate thresholds: 0.01, 0.02, ..., 0.99 (step 0.01).
DEFAULT_THRESHOLDS = tuple(round(t / 100, 2) for t in range(1, 100))


def alarm_summary(y_true, alarms, *, fn_cost: float, fp_cost: float = 1) -> dict:
    """Confusion matrix, recall, precision and cost of a fixed set of 0/1 alarms.

    Precision is reported as 0.0 when there is no alarm at all (nothing to be right about).
    """
    y = _labels(y_true)
    alarm = np.asarray(alarms).astype(bool)
    if alarm.shape != y.shape:
        raise ValueError(f"y_true has {len(y)} values but alarms has {len(alarm)}")
    _check_costs(fn_cost, fp_cost)
    tp = int(np.sum(alarm & y))
    fp = int(np.sum(alarm & ~y))
    fn = int(np.sum(~alarm & y))
    tn = int(np.sum(~alarm & ~y))
    cost = fn_cost * fn + fp_cost * fp
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "alarms": tp + fp,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "cost": cost,
        "expected_cost": cost / len(y) if len(y) else 0.0,
    }


def cost_curve(
    y_true, proba, *, fn_cost: float, fp_cost: float = 1, thresholds: Sequence[float] = DEFAULT_THRESHOLDS
) -> list[dict]:
    """One row per threshold (in the given order): threshold + alarm_summary at that threshold."""
    p = np.asarray(proba, dtype=float)
    y = _labels(y_true)
    if p.shape != y.shape:
        raise ValueError(f"y_true has {len(y)} values but proba has {len(p)}")
    return [
        {"threshold": float(t), **alarm_summary(y, p >= t, fn_cost=fn_cost, fp_cost=fp_cost)}
        for t in thresholds
    ]


def min_cost_threshold(
    y_true, proba, *, fn_cost: float, fp_cost: float = 1, thresholds: Sequence[float] = DEFAULT_THRESHOLDS
) -> dict:
    """The cost_curve row with the lowest cost (ties: fewer FN, then fewer FP, then lower threshold)."""
    curve = cost_curve(y_true, proba, fn_cost=fn_cost, fp_cost=fp_cost, thresholds=thresholds)
    return min(curve, key=lambda row: (row["cost"], row["fn"], row["fp"], row["threshold"]))


def precision_floor_threshold(
    y_true,
    proba,
    *,
    min_precision: float,
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
    fn_cost: float = 10.0,
    fp_cost: float = 1,
) -> dict | None:
    """D13-B (the control): among thresholds with precision >= min_precision, the highest recall.

    "At least min_precision of the alarms must be real; within that, catch as many as possible."
    A threshold with no alarm never qualifies. Ties: fewer FN (= same thing as higher recall),
    then fewer FP, then the lower threshold. None when no threshold reaches the floor.
    The row also carries the cost at fn_cost:fp_cost, so it can sit in the same table.
    """
    if not 0 < min_precision <= 1:
        raise ValueError(f"min_precision must be in (0, 1], got {min_precision}")
    curve = cost_curve(y_true, proba, fn_cost=fn_cost, fp_cost=fp_cost, thresholds=thresholds)
    qualifying = [row for row in curve if row["alarms"] > 0 and row["precision"] >= min_precision]
    if not qualifying:
        return None
    return min(qualifying, key=lambda row: (row["fn"], row["fp"], row["threshold"]))


def _labels(y_true) -> np.ndarray:
    return np.asarray(y_true).astype(int) == 1


def _check_costs(fn_cost: float, fp_cost: float) -> None:
    if fn_cost <= 0 or fp_cost <= 0:
        raise ValueError(f"costs must be positive, got fn_cost={fn_cost}, fp_cost={fp_cost}")
