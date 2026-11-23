"""SPC +-3 sigma rule: the traditional baseline the model has to beat (D16).

For each raw numeric sensor column, the control limits are mean +- 3 * std, estimated
from the NORMAL rows of the training data only (machine_failure = 0), with the sample
standard deviation (ddof = 1). A reading raises an alarm when any column falls strictly
outside its limits; a reading exactly on a limit is in control.

Why only the normal rows: control limits describe the process "when it is in control"
(SPC phase I). Failures are what the rule should flag, so letting them into the estimate
would widen the limits with exactly the readings we want to catch.

No run rules (Western Electric "7 points in a row", trends, ...): those need the readings
in time order, and AI4I's time order is simulated (ADR-003, D16). Each reading is judged
on its own.

It has fit/predict like a scikit-learn classifier, but no predict_proba: it only says
alarm / no alarm, so it has no PR-AUC and no threshold to tune.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator

from ml.features import NUMERIC_COLUMNS

SIGMAS = 3.0


class SigmaRule(BaseEstimator):
    """Alarm when any of NUMERIC_COLUMNS is outside mean +- sigmas * std of the normal training rows."""

    def __init__(self, sigmas: float = SIGMAS):
        self.sigmas = sigmas

    def fit(self, X: pd.DataFrame, y) -> SigmaRule:
        normal = X.loc[np.asarray(y).astype(int) == 0, NUMERIC_COLUMNS].astype(float)
        if len(normal) < 2:
            raise ValueError("need at least 2 normal rows (machine_failure = 0) to estimate control limits")
        mean, std = normal.mean(), normal.std(ddof=1)
        self.limits_ = {
            column: (float(mean[column] - self.sigmas * std[column]), float(mean[column] + self.sigmas * std[column]))
            for column in NUMERIC_COLUMNS
        }
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        values = X[NUMERIC_COLUMNS].astype(float).to_numpy()
        low = np.array([self.limits_[c][0] for c in NUMERIC_COLUMNS])
        high = np.array([self.limits_[c][1] for c in NUMERIC_COLUMNS])
        return ((values < low) | (values > high)).any(axis=1).astype(int)
