"""Drift demo (D21): watch PSI go from stable to alert.

    python -m scripts.drift_demo                       # API at http://127.0.0.1:8000
    python -m scripts.drift_demo --api http://host:8001

1. Takes a random sample of real readings from sensor_readings (MYSQL_* from .env),
   sends them to POST /predict and prints GET /metrics: the inputs look like training,
   so every item should be stable.
2. Takes another sample, shifts it the way a factory might drift (ambient temperature
   up 5 K, which lifts the process temperature by the same 5 K; tools replaced late,
   so tool wear is 100 min higher), sends it, and prints GET /metrics again: the shifted
   features, and the predicted probability, should now be alerts.

Each step sends as many readings as the API's drift window (DRIFT_WINDOW, 500 by
default), so the second /metrics sees only shifted readings. The API writes the
prediction log after it answers, so the script waits until the batch is in
prediction_logs (found by the request_id of the response) before asking for /metrics.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

import pymysql

from common.config import MissingSettingError, load_mysql_settings
from common.db import connect
from ml.features import RAW_COLUMNS

LEVEL_NAMES = {"stable": "穩定", "watch": "注意", "alert": "警示",
               "insufficient_data": "樣本不足", "no_baseline": "無基準"}
FLOAT_COLUMNS = ("air_temp_k", "process_temp_k", "torque_nm")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="API base URL (default %(default)s)")
    parser.add_argument("--seed", type=int, default=42, help="sample seed; the shifted step uses seed + 1")
    parser.add_argument("--air-temp-shift", type=float, default=5.0, help="K added to both temperatures")
    parser.add_argument("--tool-wear-shift", type=int, default=100, help="min added to tool wear")
    args = parser.parse_args(argv)
    api = args.api.rstrip("/")

    try:
        metrics = _get(f"{api}/metrics")
        conn = connect(load_mysql_settings())
    except (DemoError, MissingSettingError, pymysql.err.MySQLError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    try:
        n = metrics["window_size"]
        print(f"API {api}  model {metrics['model_version']}  window: latest {n} predictions "
              f"(PSI needs at least {metrics['min_samples']})")

        normal = _sample(conn, n, args.seed)
        print(f"\n[1/2] {n} real readings from sensor_readings (random sample, seed {args.seed})")
        _send_and_report(api, conn, normal)

        shifted = [_shift(r, args.air_temp_shift, args.tool_wear_shift) for r in _sample(conn, n, args.seed + 1)]
        print(f"\n[2/2] {n} more real readings (seed {args.seed + 1}), shifted: air and process temperature "
              f"{args.air_temp_shift:+g} K, tool wear {args.tool_wear_shift:+d} min")
        _send_and_report(api, conn, shifted)
    except DemoError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


class DemoError(RuntimeError):
    pass


def _sample(conn, n: int, seed: int) -> list[dict]:
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(f"SELECT {', '.join(RAW_COLUMNS)} FROM sensor_readings ORDER BY RAND(%s) LIMIT %s", (seed, n))
        rows = cur.fetchall()
    if len(rows) < n:
        raise DemoError(f"sensor_readings has {len(rows)} rows, the demo needs {n}; run the ETL first")
    return [{**r, **{c: float(r[c]) for c in FLOAT_COLUMNS}} for r in rows]


def _shift(reading: dict, temp_k: float, wear_min: int) -> dict:
    return {
        **reading,
        "air_temp_k": round(reading["air_temp_k"] + temp_k, 1),
        "process_temp_k": round(reading["process_temp_k"] + temp_k, 1),
        "tool_wear_min": reading["tool_wear_min"] + wear_min,
    }


def _send_and_report(api: str, conn, readings: list[dict]) -> None:
    answer = _post(f"{api}/predict", {"readings": readings})
    alarms = sum(p["failure_predicted"] for p in answer["predictions"])
    print(f"POST /predict: {len(readings)} predictions, {alarms} alarms (threshold {answer['threshold']}), "
          f"request_id {answer['request_id']}")
    _wait_until_logged(conn, answer["request_id"], len(readings))
    _print_metrics(_get(f"{api}/metrics"))


def _wait_until_logged(conn, request_id: str, expected: int, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        conn.commit()  # end the previous read so the next one sees new rows
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM prediction_logs WHERE request_id = %s", (request_id,))
            (count,) = cur.fetchone()
        if count >= expected:
            return
        if time.monotonic() > deadline:
            raise DemoError(f"only {count} of {expected} predictions of request {request_id} reached prediction_logs "
                            f"after {timeout_s:g} s; check the API log for 'prediction log not written'")
        time.sleep(0.2)


def _print_metrics(metrics: dict) -> None:
    print(f"GET /metrics: {metrics['samples']} logged predictions of {metrics['model_version']}")
    print(f"  {'item':<22}{'PSI':>9}  level")
    for item in metrics["items"]:
        value = "-" if item["psi"] is None else f"{item['psi']:.4f}"
        print(f"  {item['name']:<22}{value:>9}  {item['level']} {LEVEL_NAMES[item['level']]}")
    level = metrics["overall_level"]
    print(f"  overall: {level} {LEVEL_NAMES[level]}")


def _get(url: str) -> dict:
    return _call(urllib.request.Request(url))


def _post(url: str, body: dict) -> dict:
    data = json.dumps(body).encode("utf-8")
    return _call(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}))


def _call(request: urllib.request.Request) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise DemoError(f"{request.get_method()} {request.full_url} answered {exc.code}: "
                        f"{exc.read().decode('utf-8', 'replace')}") from None
    except urllib.error.URLError as exc:
        raise DemoError(f"cannot reach {request.full_url} ({exc.reason}); is the API running? "
                        "docker compose --profile api up -d --build") from None


if __name__ == "__main__":
    sys.exit(main())
