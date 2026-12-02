"""The two prediction tools (ticket 14, D32): current state and what-if, kept apart.

    predict_machine_risk(machine_id, last_n)  "is machine 3 at risk now?"
        newest last_n readings of the machine (read-only account) -> POST /predict -> summary
    predict(readings)                          "what if torque were 60 Nm at 1300 rpm?"
        readings the LLM supplies -> POST /predict -> one probability per reading

Why two tools instead of one predict with an optional machine_id: the LLM picks a tool by
its name and description. "Look up the machine" and "score values I made up" are different
questions with different inputs, and an answer about made-up values must never read as the
machine's real state. Separate tools make that choice explicit, visible in the call log,
and testable.

Neither tool loads the model (D32): both call the prediction API, which also logs every
prediction in prediction_logs (D21).

Argument limits (machine 1-10, last_n 1-50, at most 20 readings, every sensor field
present and in range) sit in the tool signatures: the SDK turns them into the JSON schema
the LLM sees and checks every call against it, so a call that breaks them never reaches
the code below. The SDK's error then names the field ("readings.0.tool_wear_min Field
required").
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from api.schemas import Reading
from common.config import McpSettings, MySQLSettings
from etl.simulate import MACHINE_COUNT
from mcp_server.call_log import CallLog
from mcp_server.machine_readings import MachineReading, ReadingsUnavailableError, fetch_recent_readings
from mcp_server.predict_api import PredictApiError, call_predict

DEFAULT_LAST_N = 10
MAX_LAST_N = 50
MAX_WHAT_IF_READINGS = 20
PROBABILITY_DIGITS = 4

FetchReadings = Callable[[MySQLSettings, int, int], list[MachineReading]]

SIMULATED_NOTE = ("machine_id and reading_ts are simulated (the AI4I 2020 data has neither); "
                  "the sensor values and failure labels are real.")

RISK_DESCRIPTION = f"""\
Current failure risk of ONE machine, from its own newest readings in the factory database.

Use it for questions about a machine's present state: "Is machine 3 at risk now?", "How
risky are machine 7's latest readings?". To compare machines, call it once per machine
(machines are numbered 1 to {MACHINE_COUNT}). Do NOT use it for hypothetical values ("what if
the torque were 60 Nm?"): that is the `predict` tool.

What it does: takes the newest `last_n` readings of `machine_id` (default {DEFAULT_LAST_N}, at most
{MAX_LAST_N}) from sensor_readings and scores each with the failure-prediction model.

Returns: `latest` (the newest reading with its failure_probability and failure_predicted),
`max` (the riskiest of the readings), `mean_failure_probability`, `flagged` (how many
readings are at or above the threshold), `threshold`, `model_version`, the period covered
and every scored reading.

How to read it:
- failure_probability is the model's probability (0 to 1) that the reading ends in a
  machine failure. failure_predicted is failure_probability >= threshold.
- The threshold is cost-based (a missed failure costs 10 times a false alarm), so it is
  low and flags generously: a flag means "inspect", not "it will fail".
- Base the answer on `latest` and on the trend; mention the threshold.
- {SIMULATED_NOTE}
"""

PREDICT_DESCRIPTION = f"""\
What-if analysis: failure probability for sensor values the user gives or proposes. The
values are NOT looked up and NOT stored as readings; nothing here describes a real machine.

Use it for "What happens if the torque is 60 Nm at 1300 rpm?", "Is tool wear 220 min with
these settings risky?", or to compare a few settings side by side (up to
{MAX_WHAT_IF_READINGS} readings in one call). For a machine's current state use
`predict_machine_risk` instead.

Every reading needs all six fields:
- quality_type: "L", "M" or "H" (product quality variant)
- air_temp_k, process_temp_k: kelvin (°C + 273.15). Data range: air about 295-304 K,
  process about 305-314 K (process is normally about 10 K above air).
- rotational_speed_rpm: integer, data range about 1170-2890
- torque_nm: data range about 4-77
- tool_wear_min: integer minutes, data range 0-253
If the user gives only some values, take the others from a real reading (for example the
machine's newest reading via query_sql) or ask the user, and say in the answer which values
you assumed. Never leave a field out: the call is rejected and names the missing field.

Returns one failure_probability and failure_predicted per reading, in order, with the
cost-based threshold (a missed failure costs 10 times a false alarm, so it flags
generously) and the model version. Present the result as a hypothetical.
"""

MachineId = Annotated[int, Field(ge=1, le=MACHINE_COUNT, description=f"machine number, 1 to {MACHINE_COUNT}")]
LastN = Annotated[int, Field(ge=1, le=MAX_LAST_N,
                             description=f"how many of the newest readings to score, 1 to {MAX_LAST_N}")]
Readings = Annotated[list[Reading], Field(min_length=1, max_length=MAX_WHAT_IF_READINGS,
                                          description=f"1 to {MAX_WHAT_IF_READINGS} hypothetical readings")]


def register(server: MCPServer, settings: McpSettings, *,
             fetch_readings: FetchReadings = fetch_recent_readings,
             transport: httpx.BaseTransport | None = None) -> None:
    """Add both tools. Tests pass a fake `fetch_readings` and an httpx MockTransport."""
    risk_log = CallLog(settings.log_dir, "predict_machine_risk")
    what_if_log = CallLog(settings.log_dir, "predict")

    def predict_machine_risk(machine_id: MachineId, last_n: LastN = DEFAULT_LAST_N) -> CallToolResult:
        return machine_risk(machine_id, last_n, settings, risk_log, fetch_readings, transport)

    def predict(readings: Readings) -> CallToolResult:
        return what_if([r.model_dump() for r in readings], settings, what_if_log, transport)

    # Read-only from the user's point of view; the API does append each prediction to its
    # own log (prediction_logs), as it does for every caller.
    annotations = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    server.add_tool(predict_machine_risk, name="predict_machine_risk", title="Current failure risk of a machine",
                    description=RISK_DESCRIPTION, annotations=annotations)
    server.add_tool(predict, name="predict", title="What-if failure prediction",
                    description=PREDICT_DESCRIPTION, annotations=annotations)


def machine_risk(machine_id: int, last_n: int, settings: McpSettings, log: CallLog,
                 fetch_readings: FetchReadings, transport: httpx.BaseTransport | None) -> CallToolResult:
    """Fetch, score and summarize. Never raises: every failure is an error result."""
    started = time.monotonic()
    args = {"machine_id": machine_id, "last_n": last_n}

    if settings.readonly_db is None:
        return _done(log, started, args, error=f"The database is not configured for this tool: "
                                               f"{settings.unavailable_reason}")
    try:
        recent = fetch_readings(settings.readonly_db, machine_id, last_n)
    except ReadingsUnavailableError as exc:
        return _done(log, started, args, error=f"Could not read machine {machine_id}'s readings: {exc}")
    if not recent:
        return _done(log, started, args, error=f"Machine {machine_id} has no readings in sensor_readings. "
                                               "Has the ETL been run (python -m etl.load)?")
    try:
        answer = call_predict(settings.api_url, [r.reading for r in recent], transport=transport)
    except PredictApiError as exc:
        return _done(log, started, args, error=str(exc))

    scored = [
        {"udi": r.udi, "reading_ts": r.reading_ts, **r.reading,
         "failure_probability": round(p, PROBABILITY_DIGITS), "failure_predicted": flag}
        for r, p, flag in zip(recent, answer.probabilities, answer.predicted)
    ]
    latest = scored[-1]
    riskiest = max(scored, key=lambda s: s["failure_probability"])
    flagged = sum(s["failure_predicted"] for s in scored)
    mean = round(sum(answer.probabilities) / len(answer.probabilities), PROBABILITY_DIGITS)
    state = "AT OR ABOVE" if latest["failure_predicted"] else "below"
    data = {
        "machine_id": machine_id,
        "summary": (f"Machine {machine_id}: newest reading ({latest['reading_ts']}) has failure probability "
                    f"{latest['failure_probability']:.4f}, {state} the threshold {answer.threshold:.4f}; "
                    f"{flagged} of the last {len(scored)} readings are at or above it; "
                    f"highest {riskiest['failure_probability']:.4f} at {riskiest['reading_ts']}."),
        "readings_used": len(scored),
        "last_n_requested": last_n,
        "period": {"from": scored[0]["reading_ts"], "to": latest["reading_ts"]},
        "threshold": answer.threshold,
        "model_version": answer.model_version,
        "latest": latest,
        "max": {k: riskiest[k] for k in ("udi", "reading_ts", "failure_probability", "failure_predicted")},
        "mean_failure_probability": mean,
        "flagged": flagged,
        "readings": [{k: s[k] for k in ("udi", "reading_ts", "failure_probability", "failure_predicted")}
                     for s in scored],
        "request_id": answer.request_id,
        "note": SIMULATED_NOTE,
    }
    return _done(log, started, args, data=data, request_id=answer.request_id, readings_used=len(scored),
                 latest_probability=latest["failure_probability"], flagged=flagged)


def what_if(readings: list[dict[str, Any]], settings: McpSettings, log: CallLog,
            transport: httpx.BaseTransport | None) -> CallToolResult:
    """Score the given readings. Never raises: every failure is an error result."""
    started = time.monotonic()
    args = {"readings": readings}
    try:
        answer = call_predict(settings.api_url, readings, transport=transport)
    except PredictApiError as exc:
        return _done(log, started, args, error=str(exc))
    data = {
        "hypothetical": True,
        "threshold": answer.threshold,
        "model_version": answer.model_version,
        "predictions": [
            {"reading": reading, "failure_probability": round(p, PROBABILITY_DIGITS), "failure_predicted": flag}
            for reading, p, flag in zip(readings, answer.probabilities, answer.predicted)
        ],
        "request_id": answer.request_id,
        "note": "Hypothetical values supplied by the caller, not a machine's real readings.",
    }
    return _done(log, started, args, data=data, request_id=answer.request_id,
                 probabilities=[round(p, PROBABILITY_DIGITS) for p in answer.probabilities])


def _done(log: CallLog, started: float, args: dict[str, Any], *, data: dict[str, Any] | None = None,
          error: str | None = None, **fields: Any) -> CallToolResult:
    """Log the call (one JSON line) and build the MCP result: the data, or an error the LLM can relay."""
    elapsed_ms = round((time.monotonic() - started) * 1000)
    if data is None:
        log.write(**args, status="error", elapsed_ms=elapsed_ms, error=error)
        return CallToolResult(content=[TextContent(type="text", text=error)], is_error=True)
    log.write(**args, status="ok", elapsed_ms=elapsed_ms, error=None, **fields)
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
                          structured_content=data)
