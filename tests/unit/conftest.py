"""Fixtures shared by the unit tests: model folders for the prediction API (ticket 07)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sklearn.pipeline import Pipeline

from model_fixtures import small_model, write_model_dir


@pytest.fixture(scope="session")
def trained_small_model() -> Pipeline:
    return small_model()


@pytest.fixture
def model_dir(tmp_path, trained_small_model) -> Path:
    """A model folder with the small logistic model and a known threshold of 0.37."""
    return write_model_dir(tmp_path / "models", trained_small_model, version="test-logreg-1", threshold=0.37)
