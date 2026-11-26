"""Load the primary model for serving: current.json -> joblib Pipeline + JSON metadata (D19, ADR-008).

    model = load_model(Path("models"))   # LoadedModel, or ModelUnavailable saying why
    model.pipeline.predict_proba(raw_readings_dataframe)[:, 1]
    model.threshold                      # the cost-based threshold chosen by python -m ml.select

The checks below refuse a model rather than serve wrong answers: the API's request schema
is fixed to ml.features.RAW_COLUMNS, and a joblib file only loads reliably with the
scikit-learn version that wrote it. ModelStore keeps the loaded model for the API and
retries the load while there is none, so a model selected after start-up is picked up
without a restart.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import joblib
import sklearn

from ml.features import RAW_COLUMNS

CURRENT_FILE = "current.json"
HOW_TO_FIX = "select a model with python -m ml.select"


class ModelUnavailable(RuntimeError):
    """No usable model in the model folder; the message says why and what to run."""


@dataclass(frozen=True)
class LoadedModel:
    version: str
    threshold: float
    pipeline: object = field(repr=False)
    metadata: dict = field(repr=False)  # the whole JSON metadata (ticket 08 reads the drift baseline from it)


def load_model(model_dir: Path) -> LoadedModel:
    """The model models/current.json points at. Raises ModelUnavailable with the reason."""
    pointer = _read_json(model_dir / CURRENT_FILE)
    try:
        metadata_file, model_file = pointer["metadata_file"], pointer["model_file"]
    except (KeyError, TypeError):
        raise ModelUnavailable(f"{model_dir / CURRENT_FILE} lacks metadata_file / model_file; {HOW_TO_FIX}") from None
    metadata = _read_json(model_dir / metadata_file)

    version = metadata.get("model_version")
    threshold = metadata.get("threshold")
    if not isinstance(version, str) or not version:
        raise ModelUnavailable(f"{model_dir / metadata_file} has no model_version; {HOW_TO_FIX}")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise ModelUnavailable(f"{model_dir / metadata_file} has no threshold between 0 and 1; {HOW_TO_FIX}")
    if metadata.get("raw_input_columns") != list(RAW_COLUMNS):
        raise ModelUnavailable(
            f"model {version} expects raw_input_columns {metadata.get('raw_input_columns')}, "
            f"this API sends {list(RAW_COLUMNS)}"
        )
    saved_with = metadata.get("sklearn_version")
    if saved_with != sklearn.__version__:
        raise ModelUnavailable(
            f"model {version} was saved with scikit-learn {saved_with}, this service runs scikit-learn "
            f"{sklearn.__version__} (ADR-008); {HOW_TO_FIX} using the same versions as requirements.txt"
        )

    path = model_dir / model_file
    if not path.is_file():
        raise ModelUnavailable(f"model file {path} not found; {HOW_TO_FIX}")
    try:
        pipeline = joblib.load(path)
    except Exception as exc:  # a truncated or foreign file: report it, never crash the service
        raise ModelUnavailable(f"cannot load {path}: {type(exc).__name__}: {exc}") from exc
    if not hasattr(pipeline, "predict_proba"):
        raise ModelUnavailable(f"{path} is not a classifier with predict_proba")
    return LoadedModel(version=version, threshold=float(threshold), pipeline=pipeline, metadata=metadata)


class ModelStore:
    """The model the API serves. Loaded once; while none is loaded, every get() tries again."""

    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self._model: LoadedModel | None = None
        self._lock = threading.Lock()

    def get(self) -> LoadedModel:
        """The loaded model, or ModelUnavailable with the reason of this attempt."""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    self._model = load_model(self.model_dir)  # ModelUnavailable propagates
        return self._model


def _read_json(path: Path) -> dict:
    if not path.is_file():
        raise ModelUnavailable(f"{path} not found; {HOW_TO_FIX}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelUnavailable(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelUnavailable(f"{path} is not a JSON object")
    return data
