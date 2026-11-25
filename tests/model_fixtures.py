"""Small models for the prediction API tests (unit and integration), trained here on synthetic data.

No database and no real data: CI builds these in well under a second. The folder a
fixture writes has the same layout python -m ml.select writes (current.json -> the
joblib Pipeline and its JSON metadata), with only the metadata keys the API reads.
"""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.features import RAW_COLUMNS, FeatureBuilder

# Hand-written readings, not taken from any data set.
NORMAL_READING = {  # the readings of AI4I UDI 1: mid speed, mid torque, a new tool
    "quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6,
    "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0,
}
OVERSTRAIN_READING = {  # worn tool under high torque: tool_wear x torque = 240 x 68 = 16,320
    "quality_type": "L", "air_temp_k": 299.0, "process_temp_k": 309.2,
    "rotational_speed_rpm": 1210, "torque_nm": 68.0, "tool_wear_min": 240,
}


def synthetic_readings(n_normal: int = 300, n_failure: int = 30, seed: int = 0) -> tuple[pd.DataFrame, np.ndarray]:
    """Normal readings plus overstrain failures (worn tool under high torque)."""
    rng = np.random.default_rng(seed)

    def block(n, wear, torque, rpm):
        air = rng.normal(300.0, 2.0, n)
        return pd.DataFrame({
            "quality_type": rng.choice(["L", "M", "H"], n),
            "air_temp_k": air.round(1),
            "process_temp_k": (air + rng.normal(10.0, 1.0, n)).round(1),
            "rotational_speed_rpm": rng.integers(*rpm, n),
            "torque_nm": rng.uniform(*torque, n).round(1),
            "tool_wear_min": rng.integers(*wear, n),
        })

    X = pd.concat([
        block(n_normal, wear=(0, 200), torque=(25.0, 50.0), rpm=(1400, 1700)),
        block(n_failure, wear=(200, 250), torque=(60.0, 75.0), rpm=(1150, 1300)),
    ], ignore_index=True)[RAW_COLUMNS]
    y = np.array([0] * n_normal + [1] * n_failure)
    return X, y


def small_model() -> Pipeline:
    """A real Pipeline (feature step + scaler + logistic regression), like ml.select builds."""
    X, y = synthetic_readings()
    return Pipeline([
        ("features", FeatureBuilder()), ("scale", StandardScaler()), ("model", LogisticRegression(max_iter=1000)),
    ]).fit(X, y)


def constant_model(failures: int, rows: int) -> Pipeline:
    """Every reading gets the same probability: failures / rows, the training failure rate."""
    X, _ = synthetic_readings(n_normal=rows, n_failure=0)
    y = np.array([1] * failures + [0] * (rows - failures))
    return Pipeline([("features", FeatureBuilder()), ("model", DummyClassifier(strategy="prior"))]).fit(X, y)


def write_model_dir(
    folder: Path, pipeline, *, version: str, threshold: float,
    sklearn_version: str | None = None, raw_input_columns: list[str] | None = None,
    feature_distribution: dict | None = None,
) -> Path:
    """Save `pipeline` the way python -m ml.select does: <version>.joblib, <version>.json, current.json.

    feature_distribution: the drift baseline (ticket 08), shaped like ml.select writes it:
    {"features": {name: {"cuts", "proportions"}}, "failure_probability": {"cuts", "proportions"}}.
    """
    folder.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, folder / f"{version}.joblib")
    metadata = {
        "model_version": version,
        "model_file": f"{version}.joblib",
        "raw_input_columns": raw_input_columns or list(RAW_COLUMNS),
        "decision_rule": "alarm (failure predicted) when failure probability >= threshold",
        "threshold": threshold,
        "sklearn_version": sklearn_version or sklearn.__version__,
    }
    if feature_distribution is not None:
        metadata["feature_distribution"] = feature_distribution
    (folder / f"{version}.json").write_text(json.dumps(metadata), encoding="utf-8")
    (folder / "current.json").write_text(json.dumps({
        "model_version": version, "model_file": f"{version}.joblib", "metadata_file": f"{version}.json",
        "updated_at": "2026-11-25T00:00:00+00:00",
    }), encoding="utf-8")
    return folder
