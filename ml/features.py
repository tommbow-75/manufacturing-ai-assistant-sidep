"""The feature step of the model Pipeline: raw readings in, model features out (D15, D19, ADR-008).

It lives inside the saved Pipeline, so whoever uses the model (the API, the MCP tools,
a notebook) only sends raw readings with the sensor_readings column names; how the
features are computed never leaves this file. Training and serving cannot drift apart.

The step is stateless: it learns nothing in fit(), so each row's features depend only
on that row, never on the rest of the batch or on the training data. It is a plain
module-level class (no lambda), so joblib can pickle it.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

QUALITY_TYPES = ("L", "M", "H")
NUMERIC_COLUMNS = ["air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min"]
# What a caller must send: raw readings, named as in sensor_readings.
RAW_COLUMNS = ["quality_type", *NUMERIC_COLUMNS]
DERIVED_COLUMNS = ["temp_diff_k", "power_w", "strain_min_nm"]
QUALITY_TYPE_COLUMNS = [f"quality_type_{t}" for t in QUALITY_TYPES]
# What the model sees, in this order. Failure modes, machine_id and the identifier
# columns are never among them: the failure modes are the answer itself (leakage),
# machine_id is simulated (ADR-003), and udi / product_id / reading_ts carry no physics.
FEATURE_NAMES = [*NUMERIC_COLUMNS, *DERIVED_COLUMNS, *QUALITY_TYPE_COLUMNS]
# D15-B control (ticket 06): the same model without the derived features.
RAW_FEATURE_NAMES = [*NUMERIC_COLUMNS, *QUALITY_TYPE_COLUMNS]

_RPM_TO_RAD_PER_S = 2 * math.pi / 60


def power_w(torque_nm, rotational_speed_rpm):
    """Mechanical power [W] = torque [Nm] x angular speed [rad/s] (PWF, D15, D16).

    Numbers or pandas Series. The one place the formula lives: the model's feature step
    and the dashboard's SPC chart (ticket 09) both call it.
    """
    return torque_nm * rotational_speed_rpm * _RPM_TO_RAD_PER_S


class FeatureBuilder(TransformerMixin, BaseEstimator):
    """Turn a DataFrame of raw readings into the FEATURE_NAMES columns.

    Derived features (docs/ai4i-data-guide.html section 6), each tied to a failure rule:
      temp_diff_k   = process_temp_k - air_temp_k                  (HDF)
      power_w       = torque_nm * rotational_speed_rpm * 2*pi/60   (PWF)
      strain_min_nm = tool_wear_min * torque_nm                    (OSF)
    quality_type becomes three 0/1 columns, always all three, even if the input has
    only one type. Other input columns are ignored.

    derived=False drops the three derived features (RAW_FEATURE_NAMES): the D15-B control
    that shows how much the derived features are worth.
    """

    def __init__(self, derived: bool = True):
        self.derived = derived

    def fit(self, X: pd.DataFrame, y=None) -> FeatureBuilder:
        _check(X)
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        _check(X)
        out = X[NUMERIC_COLUMNS].astype(float).reset_index(drop=True)
        out["temp_diff_k"] = out["process_temp_k"] - out["air_temp_k"]
        out["power_w"] = power_w(out["torque_nm"], out["rotational_speed_rpm"])
        out["strain_min_nm"] = out["tool_wear_min"] * out["torque_nm"]
        quality_type = X["quality_type"].reset_index(drop=True)
        for t, column in zip(QUALITY_TYPES, QUALITY_TYPE_COLUMNS):
            out[column] = (quality_type == t).astype(int)
        return out[self._names()]

    def get_feature_names_out(self, input_features=None):
        return np.asarray(self._names(), dtype=object)

    def _names(self) -> list[str]:
        return FEATURE_NAMES if self.derived else RAW_FEATURE_NAMES

    def __setstate__(self, state: dict) -> None:
        # Pipelines saved by ticket 05 predate `derived`: they always used the derived features.
        state.setdefault("derived", True)
        super().__setstate__(state)

    def __sklearn_is_fitted__(self) -> bool:
        return True  # nothing to learn


def _check(X) -> None:
    if not isinstance(X, pd.DataFrame):
        raise TypeError(f"expected a pandas DataFrame of raw readings, got {type(X).__name__}")
    missing = sorted(set(RAW_COLUMNS) - set(X.columns))
    if missing:
        raise ValueError(f"missing raw reading column(s): {', '.join(missing)}")
    unknown = sorted({str(v) for v in X["quality_type"] if v not in QUALITY_TYPES})
    if unknown:
        raise ValueError(
            f"quality_type must be one of {', '.join(QUALITY_TYPES)}, got " + ", ".join(repr(v) for v in unknown)
        )
