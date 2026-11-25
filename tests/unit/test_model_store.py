"""Spec for loading the primary model for serving (D19, ADR-008): models/current.json ->
the joblib Pipeline and its metadata (version, cost-based threshold).

The folders are written by tests/unit/conftest.py in the layout python -m ml.select uses;
tests/integration/test_select.py checks the API against a real ml.select output.
"""

import json

import pandas as pd
import pytest

from api.model_store import ModelUnavailable, load_model
from model_fixtures import NORMAL_READING, OVERSTRAIN_READING, write_model_dir


def test_loads_the_model_current_json_points_at_with_its_version_and_threshold(model_dir):
    model = load_model(model_dir)

    assert (model.version, model.threshold) == ("test-logreg-1", 0.37)
    proba = model.pipeline.predict_proba(pd.DataFrame([NORMAL_READING, OVERSTRAIN_READING]))[:, 1]
    assert proba[0] < 0.05 and proba[1] > 0.95


def test_no_model_folder_is_a_clear_error_that_says_what_to_run(tmp_path):
    with pytest.raises(ModelUnavailable) as exc_info:
        load_model(tmp_path / "models")
    message = str(exc_info.value)
    assert "current.json" in message and "python -m ml.select" in message


def test_folder_without_current_json_is_a_clear_error(tmp_path):
    (tmp_path / "models").mkdir()
    with pytest.raises(ModelUnavailable, match="current.json"):
        load_model(tmp_path / "models")


def test_current_json_that_is_not_json_is_a_clear_error(model_dir):
    (model_dir / "current.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ModelUnavailable, match="current.json"):
        load_model(model_dir)


def test_missing_model_file_is_named_in_the_error(model_dir):
    (model_dir / "test-logreg-1.joblib").unlink()
    with pytest.raises(ModelUnavailable, match="test-logreg-1.joblib"):
        load_model(model_dir)


def test_missing_metadata_file_is_named_in_the_error(model_dir):
    (model_dir / "test-logreg-1.json").unlink()
    with pytest.raises(ModelUnavailable, match="test-logreg-1.json"):
        load_model(model_dir)


def test_metadata_without_a_threshold_is_refused(model_dir):
    path = model_dir / "test-logreg-1.json"
    metadata = json.loads(path.read_text(encoding="utf-8"))
    del metadata["threshold"]
    path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ModelUnavailable, match="threshold"):
        load_model(model_dir)


def test_model_saved_with_another_scikit_learn_version_is_refused(tmp_path, trained_small_model):
    # ADR-008: a joblib file is tied to the scikit-learn version that wrote it.
    folder = write_model_dir(tmp_path / "models", trained_small_model, version="old-1", threshold=0.37,
                             sklearn_version="0.24.2")
    with pytest.raises(ModelUnavailable) as exc_info:
        load_model(folder)
    assert "scikit-learn 0.24.2" in str(exc_info.value)


def test_model_expecting_other_raw_columns_is_refused(tmp_path, trained_small_model):
    # The API's request schema is the six sensor_readings columns; a model that needs
    # anything else would get wrong inputs (training-serving skew), so it is not served.
    folder = write_model_dir(tmp_path / "models", trained_small_model, version="other-1", threshold=0.37,
                             raw_input_columns=["quality_type", "air_temp_k", "humidity"])
    with pytest.raises(ModelUnavailable, match="raw_input_columns"):
        load_model(folder)
