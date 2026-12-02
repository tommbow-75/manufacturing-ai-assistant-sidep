"""The MCP server's client of the prediction API (ticket 14, D32).

    call_predict(api_url, readings) -> PredictAnswer      # one POST /predict
    raises PredictApiError with a message an LLM can relay: API not running, no model, ...

The MCP server never loads the model itself (D32): one model, one place that serves it, one
prediction log. Both predict tools go through here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

TIMEOUT_S = 10.0
START_HINT = ("Start it with `docker compose --profile api up -d` (or `uvicorn api.main:app`), "
              "or set API_URL in .env if it runs elsewhere.")


class PredictApiError(Exception):
    """The prediction API did not give a usable answer; the message says why and what to do."""


@dataclass(frozen=True)
class PredictAnswer:
    request_id: str        # the batch's id in prediction_logs
    model_version: str
    threshold: float
    probabilities: list[float]  # one per reading, in request order
    predicted: list[bool]


def call_predict(api_url: str, readings: list[dict[str, Any]], *,
                 transport: httpx.BaseTransport | None = None) -> PredictAnswer:
    """POST {api_url}/predict {"readings": [...]}. `transport` replaces the network in tests."""
    url = f"{api_url}/predict"
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT_S) as client:
            response = client.post(url, json={"readings": readings})
    except httpx.TimeoutException:
        raise PredictApiError(f"The prediction API at {api_url} did not answer within {TIMEOUT_S:g} seconds.") from None
    except httpx.HTTPError as exc:
        raise PredictApiError(
            f"The prediction API at {api_url} is not reachable ({type(exc).__name__}: {exc}). "
            f"It is probably not running. {START_HINT}") from None

    if response.status_code == 503:
        raise PredictApiError(f"The prediction API has no usable model: {_detail(response)}. "
                              "Train and select one first (python -m ml.train, python -m ml.select).")
    if response.status_code == 422:
        raise PredictApiError(f"The prediction API refused the readings: {_detail(response)}")
    if response.status_code != 200:
        raise PredictApiError(f"{url} answered HTTP {response.status_code}: {_detail(response)}")
    try:
        body = response.json()
        answer = PredictAnswer(
            request_id=str(body["request_id"]),
            model_version=str(body["model_version"]),
            threshold=float(body["threshold"]),
            probabilities=[float(p["failure_probability"]) for p in body["predictions"]],
            predicted=[bool(p["failure_predicted"]) for p in body["predictions"]],
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise PredictApiError(f"Unexpected answer from {url}: {type(exc).__name__}: {exc}") from None
    if len(answer.probabilities) != len(readings):
        raise PredictApiError(f"{url} answered {len(answer.probabilities)} predictions for {len(readings)} readings")
    return answer


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return str(detail) if detail else response.text[:300]
