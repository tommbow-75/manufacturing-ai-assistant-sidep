"""Request and response bodies of the prediction API (D20).

A reading is exactly the six raw sensor_readings columns the model Pipeline takes
(ml.features.RAW_COLUMNS); derived features are computed inside the Pipeline, never here.

Validation is deliberately strict:
- extra fields are refused: a typo such as "torque" instead of "torque_nm" must not be
  silently dropped, and a label such as machine_failure has no business in a request;
- numbers must be JSON numbers (no "42.8" strings, no true/false), integer columns must
  be integers, like the ETL's integer rule;
- physical limits are the ETL's (etl.validate.RANGES, docs/schema.md section 8), so the
  API accepts the same readings the database accepts. Unlike the ETL, more than one
  decimal place is fine: the API stores nothing in a DECIMAL(5,1) column.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from etl.validate import RANGES


def _limits(column: str) -> dict:
    low, high = RANGES[column]
    return {"ge": float(low), "le": float(high)}


class Reading(BaseModel):
    """One set of raw sensor readings, named as in sensor_readings."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, json_schema_extra={"examples": [{
        "quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6,
        "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0,
    }]})

    quality_type: Literal["L", "M", "H"] = Field(description="product quality variant")
    air_temp_k: float = Field(description="air temperature [K]", **_limits("air_temp_k"))
    process_temp_k: float = Field(description="process temperature [K]", **_limits("process_temp_k"))
    rotational_speed_rpm: int = Field(description="rotational speed [rpm]", **_limits("rotational_speed_rpm"))
    torque_nm: float = Field(description="torque [Nm]", **_limits("torque_nm"))
    tool_wear_min: int = Field(description="tool wear [min]", **_limits("tool_wear_min"))


def predict_request_model(max_batch_size: int) -> type[BaseModel]:
    """The POST /predict body, with the batch limit of this service in its schema."""
    return create_model(
        "PredictRequest",
        __config__=ConfigDict(extra="forbid"),
        readings=(list[Reading], Field(
            min_length=1, max_length=max_batch_size,
            description=f"1 to {max_batch_size} readings; one reading is a list of one",
        )),
    )


class Prediction(BaseModel):
    failure_probability: float = Field(description="model probability of a machine failure, not rounded")
    failure_predicted: bool = Field(description="failure_probability >= threshold")


class PredictResponse(BaseModel):
    model_version: str
    threshold: float = Field(description="cost-based threshold from the model metadata (FN:FP = 10:1)")
    predictions: list[Prediction] = Field(description="one per reading, in request order")


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    model_loaded: bool
    model_version: str | None = None
    threshold: float | None = None
    reason: str | None = Field(default=None, description="why no model is loaded")
