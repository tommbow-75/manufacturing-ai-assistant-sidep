"""Model selection and cost-based threshold: python -m ml.select [--evaluate-test].

    python -m ml.select                  # compare, pick, set the threshold, save the primary model
    python -m ml.select --evaluate-test  # score the current primary model on the final-test set, once

Selection (D13-D17, ADR-006, ADR-007), everything on the development set only:
1. Read sensor_readings, split with ml.data.split_dev_test (seed 42) and build the folds
   with ml.data.cv_folds once: the same rows and folds as python -m ml.train (ticket 05).
2. Three model types x {class_weight="balanced", no weighting}, 5-fold CV, PR-AUC per fold.
3. Primary model (choose_primary): among the class-weighted candidates (ADR-007; the
   unweighted runs are the control), the highest mean PR-AUC.
4. Threshold: the primary model's out-of-fold probabilities (each dev row scored by the
   fold model that never saw it), cheapest threshold on 0.01..0.99 at FN:FP = 10:1,
   with 5:1 and 20:1 for sensitivity (ml/threshold.py).
5. Controls scored the same out-of-fold way: precision >= 0.5 (D13-B), the primary model
   without the derived features (D15-B), and the SPC +-3 sigma rule (D16).
6. Refit the primary model on the whole dev set; save models/<version>.joblib, its
   metadata models/<version>.json (threshold, cost ratios, CV comparison, feature
   distribution baseline for drift, data source, versions) and models/current.json,
   the pointer the API (ticket 07) loads. The threshold-vs-cost table goes to
   reports/threshold-cost-<version>.csv.

The final-test set is sealed during selection: only its size and fingerprint are read.
--evaluate-test scores the current model on it once and records the result; it refuses
when the metadata already holds a test result, or when models/test-set-ledger.json shows
the same test rows were already used by any model (a re-selection cannot get a second look).
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.data import (
    CV_SPLITS, SEED, TARGET, TEST_SIZE, cv_folds, data_sha256, describe_source, load_training_data, split_dev_test,
)
from ml.distribution import METHOD as DISTRIBUTION_METHOD
from ml.distribution import N_BINS, feature_distribution
from ml.evaluate import cross_validate_pipeline, out_of_fold_predictions
from ml.features import FEATURE_NAMES, RAW_COLUMNS, RAW_FEATURE_NAMES, FeatureBuilder
from ml.spc import SigmaRule
from ml.threshold import DEFAULT_THRESHOLDS, alarm_summary, cost_curve, min_cost_threshold, precision_floor_threshold
from ml.train import MAX_ITER, NoTrainingData

DEFAULT_OUT_DIR = Path("models")
DEFAULT_REPORTS_DIR = Path("reports")
CURRENT_FILE = "current.json"
LEDGER_FILE = "test-set-ledger.json"

# Order matters: on a full tie the simpler model wins.
MODEL_TYPES = ("logistic_regression", "random_forest", "hist_gradient_boosting")
SHORT_NAMES = {"logistic_regression": "logreg", "random_forest": "rf", "hist_gradient_boosting": "hgb"}
WEIGHTINGS = {"class_weight_balanced": "balanced", "no_weighting": None}
# ADR-007: class weights are the imbalance treatment; the unweighted runs are the control.
PRIMARY_WEIGHTING = "class_weight_balanced"
RF_TREES = 300

COST_RATIO = 10                      # FN:FP = 10:1 (D13)
COST_RATIOS = (5, 10, 20)            # sensitivity
PRECISION_FLOOR = 0.5                # D13-B control
REFUSED = 3                          # exit code: the final-test set was already used


class NoCurrentModel(RuntimeError):
    """No models/current.json: nothing has been selected yet."""


class DataChanged(RuntimeError):
    """sensor_readings no longer holds the rows the current model was selected on."""


class TestSetAlreadyUsed(RuntimeError):
    """The final-test set was already evaluated once."""


def build_candidate(model_type: str, class_weight: str | None, *, derived: bool = True) -> Pipeline:
    """Raw readings in, failure probability out. Trees need no scaling; the settings are
    sensible defaults, deliberately not tuned on the CV folds (no wide search)."""
    features = ("features", FeatureBuilder(derived=derived))
    if model_type == "logistic_regression":  # same as ml.train.build_pipeline
        return Pipeline([features, ("scale", StandardScaler()),
                         ("model", LogisticRegression(class_weight=class_weight, max_iter=MAX_ITER))])
    if model_type == "random_forest":
        return Pipeline([features, ("model", RandomForestClassifier(
            n_estimators=RF_TREES, class_weight=class_weight, random_state=SEED, n_jobs=-1))])
    if model_type == "hist_gradient_boosting":
        # Supports class_weight natively (GradientBoostingClassifier would need sample_weight
        # passed through every fit). early_stopping=False: always 100 boosting rounds on the
        # whole training fold, instead of carving an internal validation split out of it.
        return Pipeline([features, ("model", HistGradientBoostingClassifier(
            class_weight=class_weight, early_stopping=False, random_state=SEED))])
    raise ValueError(f"unknown model type {model_type!r}")


def choose_primary(comparison: dict, *, weighting: str | None = PRIMARY_WEIGHTING) -> tuple[str, str]:
    """(model type, weighting) with the highest mean CV PR-AUC.

    Only the `weighting` candidates compete (None: all of them). Ties: lower standard
    deviation, then the simpler model (MODEL_TYPES order).
    """
    order = {m: i for i, m in enumerate(MODEL_TYPES)}
    candidates = [
        (model_type, w) for model_type, by_weighting in comparison.items() for w in by_weighting
        if weighting is None or w == weighting
    ]
    return min(candidates, key=lambda c: (
        -comparison[c[0]][c[1]]["mean"]["pr_auc"], comparison[c[0]][c[1]]["std"]["pr_auc"],
        order.get(c[0], len(order)), c[1] != PRIMARY_WEIGHTING,
    ))


def select(conn, out_dir: Path, *, reports_dir: Path = DEFAULT_REPORTS_DIR, now: datetime | None = None) -> dict:
    """Run selection steps 1-6 on `conn`'s database and return the metadata that was saved."""
    now = now or datetime.now().astimezone()
    df = load_training_data(conn)
    source = describe_source(conn)  # same transaction as the read: same snapshot
    if df.empty:
        raise NoTrainingData("no rows in sensor_readings; load data first: python -m etl.load data/raw/ai4i2020.csv")

    dev, test = split_dev_test(df)
    X, y, udis = dev[RAW_COLUMNS], dev[TARGET].to_numpy(), dev["udi"].to_numpy()
    folds = list(cv_folds().split(X, y))  # computed once, shared by every model and control

    comparison = {
        model_type: {
            name: cross_validate_pipeline(build_candidate(model_type, weight), X, y, folds, udis=udis)
            for name, weight in WEIGHTINGS.items()
        }
        for model_type in MODEL_TYPES
    }
    model_type, weighting = choose_primary(comparison)
    best_overall = choose_primary(comparison, weighting=None)
    class_weight = WEIGHTINGS[weighting]
    primary_cv = comparison[model_type][weighting]

    oof = out_of_fold_predictions(build_candidate(model_type, class_weight), X, y, folds)
    by_ratio = {f"{r}:1": min_cost_threshold(y, oof, fn_cost=r) for r in COST_RATIOS}
    curve = _cost_curve_table(y, oof)
    threshold = by_ratio[f"{COST_RATIO}:1"]["threshold"]
    controls = _controls(model_type, class_weight, X, y, folds, udis, oof, primary_cv)

    final = build_candidate(model_type, class_weight).fit(X, y)
    dev_features = final.named_steps["features"].transform(X)

    version = f"{SHORT_NAMES[model_type]}-{'balanced' if class_weight else 'unweighted'}-{now:%Y%m%d-%H%M%S}"
    test_fingerprint = data_sha256(test)
    earlier = _ledger_entry(out_dir, test_fingerprint)
    metadata = {
        "model_version": version,
        "model_type": model_type,
        "weighting": weighting,
        "class_weight": class_weight,
        "model_params": _jsonable(final.named_steps["model"].get_params()),
        "created_at": now.isoformat(timespec="seconds"),
        "model_file": f"{version}.joblib",
        "target": TARGET,
        "raw_input_columns": list(RAW_COLUMNS),
        "features": list(FEATURE_NAMES),
        "seed": SEED,
        "decision_rule": "alarm (failure predicted) when failure probability >= threshold",
        "threshold": threshold,
        "cost_ratio": {"fn": COST_RATIO, "fp": 1},
        "thresholds_by_cost_ratio": by_ratio,
        "threshold_search": {
            "on": "out-of-fold probabilities of the primary model on the development set (same 5 folds)",
            "grid": f"{DEFAULT_THRESHOLDS[0]}..{DEFAULT_THRESHOLDS[-1]} step 0.01",
            "cost": "fn_cost * FN + fp_cost * FP, in units of one false alarm; expected_cost = cost / rows",
            "ties": "fewer FN, then fewer FP, then the lower threshold",
        },
        "cost_curve": curve,
        "controls": controls,
        "cv": {
            "on": "development set only",
            "method": "StratifiedKFold",
            "n_splits": CV_SPLITS,
            "shuffle": True,
            "random_state": SEED,
            "validation_udis_sha256": [f["validation_udis_sha256"] for f in primary_cv["folds"]],
            "selection_rule": "class-weighted candidates only (ADR-007; unweighted = control); highest mean PR-AUC; "
                              "ties: lower std, then the simpler model",
            "primary": {"model_type": model_type, "weighting": weighting, "pr_auc_mean": primary_cv["mean"]["pr_auc"],
                        "pr_auc_std": primary_cv["std"]["pr_auc"]},
            "best_overall": {"model_type": best_overall[0], "weighting": best_overall[1],
                             "pr_auc_mean": comparison[best_overall[0]][best_overall[1]]["mean"]["pr_auc"]},
            "candidate_params": {
                m: _jsonable(build_candidate(m, None).named_steps["model"].get_params()) for m in MODEL_TYPES
            },
            "comparison": comparison,
        },
        "final_model": {"fitted_on": "whole development set", "fitted_rows": len(dev)},
        "split": {
            "method": "stratified random split on machine_failure, rows sorted by udi first (D17)",
            "test_size": TEST_SIZE,
            "dev_rows": len(dev),
            "dev_failures": int(dev[TARGET].sum()),
            "test_rows": len(test),
            "test_failures": int(test[TARGET].sum()),
            "test_set_sha256": test_fingerprint,
        },
        "test_set_evaluated": False,
        "test_result": None,
        "test_set_previously_used": earlier,
        "feature_distribution": {
            "method": DISTRIBUTION_METHOD,
            "n_bins": N_BINS,
            "computed_on": "development set, output of the Pipeline's feature step",
            "rows": len(dev),
            "features": feature_distribution(dev_features),
            "failure_probability": {
                "computed_on": "out-of-fold probabilities of the primary model on the development set",
                **feature_distribution(pd.DataFrame({"p": oof}))["p"],
            },
        },
        "training_data": {
            "database": source["database"],
            "table": "sensor_readings",
            "rows": len(df),
            "failures": int(df[TARGET].sum()),
            "latest_success_etl_run_id": source["latest_success_etl_run_id"],
            "data_sha256": data_sha256(df),
        },
        "label_noise": {
            "decision": "D18-A",
            "handling": "all rows kept, in training and in the test set",
            "failure_without_mode_rows": source["failure_without_mode_rows"],
        },
        "sklearn_version": sklearn.__version__,
        "python_version": platform.python_version(),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(final, out_dir / metadata["model_file"])
    _write_json(out_dir / f"{version}.json", metadata)
    _write_json(out_dir / CURRENT_FILE, {
        "model_version": version,
        "model_file": metadata["model_file"],
        "metadata_file": f"{version}.json",
        "updated_at": now.isoformat(timespec="seconds"),
    })
    _write_cost_csv(reports_dir / f"threshold-cost-{version}.csv", curve)
    return metadata


def evaluate_test(conn, out_dir: Path, *, now: datetime | None = None) -> dict:
    """Score the current primary model on the final-test set, once; return the updated metadata."""
    now = now or datetime.now().astimezone()
    pointer_path = out_dir / CURRENT_FILE
    if not pointer_path.is_file():
        raise NoCurrentModel(f"no {pointer_path}: select a model first with python -m ml.select")
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    metadata_path = out_dir / pointer["metadata_file"]
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata["test_set_evaluated"]:
        done = metadata["test_result"]
        raise TestSetAlreadyUsed(
            f"the test set was already evaluated for {metadata['model_version']} at {done['evaluated_at']} "
            f"(PR-AUC {done['pr_auc']:.4f}); it is used only once"
        )

    df = load_training_data(conn)
    if data_sha256(df) != metadata["training_data"]["data_sha256"]:
        raise DataChanged(
            f"sensor_readings changed since {metadata['model_version']} was selected, so the test set may differ; "
            "run python -m ml.select again"
        )
    dev, test = split_dev_test(df)
    fingerprint = data_sha256(test)
    earlier = _ledger_entry(out_dir, fingerprint)
    if earlier:
        raise TestSetAlreadyUsed(
            f"these test rows were already evaluated for {earlier['model_version']} at {earlier['evaluated_at']}; "
            "a new selection cannot look at them again"
        )

    pipeline = joblib.load(out_dir / pointer["model_file"])
    y = test[TARGET].to_numpy()
    proba = pipeline.predict_proba(test[RAW_COLUMNS])[:, 1]
    threshold = metadata["threshold"]
    result = {
        "evaluated_at": now.isoformat(timespec="seconds"),
        "rows": len(test),
        "failures": int(y.sum()),
        "test_set_sha256": fingerprint,
        "pr_auc": float(average_precision_score(y, proba)),
        "threshold": threshold,
        "cost_ratio": f"{COST_RATIO}:1",
        **alarm_summary(y, proba >= threshold, fn_cost=COST_RATIO),
        "by_cost_ratio": {
            ratio: {"threshold": row["threshold"],
                    **alarm_summary(y, proba >= row["threshold"], fn_cost=int(ratio.split(":")[0]))}
            for ratio, row in metadata["thresholds_by_cost_ratio"].items()
        },
        "note": "final-test set used once; not used for any choice",
    }
    metadata["test_set_evaluated"] = True
    metadata["test_result"] = result
    _write_json(metadata_path, metadata)
    ledger = _read_ledger(out_dir)
    ledger["evaluations"].append({
        "test_set_sha256": fingerprint, "model_version": metadata["model_version"],
        "evaluated_at": result["evaluated_at"], "pr_auc": result["pr_auc"],
    })
    _write_json(out_dir / LEDGER_FILE, ledger)
    return metadata


def _controls(model_type, class_weight, X, y, folds, udis, oof, primary_cv) -> dict:
    floor = precision_floor_threshold(y, oof, min_precision=PRECISION_FLOOR, fn_cost=COST_RATIO)
    raw = build_candidate(model_type, class_weight, derived=False)
    raw_cv = cross_validate_pipeline(raw, X, y, folds, udis=udis)
    raw_oof = out_of_fold_predictions(raw, X, y, folds)
    spc_alarms = out_of_fold_predictions(SigmaRule(), X, y, folds, proba=False)
    return {
        "precision_floor": {
            "method": f"D13-B: primary model, highest recall with precision >= {PRECISION_FLOOR}",
            "min_precision": PRECISION_FLOOR,
            "pr_auc": primary_cv["mean"]["pr_auc"],
            **(floor or {"threshold": None}),
        },
        "raw_features_only": {
            "method": "D15-B: primary model settings without the derived features, cheapest threshold at 10:1",
            "features": list(RAW_FEATURE_NAMES),
            "pr_auc": raw_cv["mean"]["pr_auc"],
            "pr_auc_std": raw_cv["std"]["pr_auc"],
            "pr_auc_folds": [f["pr_auc"] for f in raw_cv["folds"]],
            **min_cost_threshold(y, raw_oof, fn_cost=COST_RATIO),
        },
        "spc_3sigma": {
            "method": "D16: alarm when any raw numeric reading is outside mean +- 3 std of the normal training rows "
                      "(limits re-estimated in every fold; no run rules)",
            "pr_auc": None,
            "threshold": None,
            "limits_on_dev_set": SigmaRule().fit(X, y).limits_,
            **alarm_summary(y, spc_alarms, fn_cost=COST_RATIO),
        },
    }


def _cost_curve_table(y, oof) -> list[dict]:
    """Threshold vs cost on the whole grid: one row per threshold, the cost at every ratio."""
    curves = {r: cost_curve(y, oof, fn_cost=r) for r in COST_RATIOS}
    return [
        {"threshold": row["threshold"], "tp": row["tp"], "fp": row["fp"], "fn": row["fn"], "tn": row["tn"],
         "recall": row["recall"], "precision": row["precision"],
         **{f"cost_{r}_1": curves[r][i]["cost"] for r in COST_RATIOS}}
        for i, row in enumerate(curves[COST_RATIO])
    ]


def _write_cost_csv(path: Path, curve: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(curve[0]))
        writer.writeheader()
        for row in curve:
            writer.writerow({**row, "threshold": f"{row['threshold']:.2f}",
                             "recall": f"{row['recall']:.4f}", "precision": f"{row['precision']:.4f}"})


def _ledger_entry(out_dir: Path, fingerprint: str) -> dict | None:
    return next((e for e in _read_ledger(out_dir)["evaluations"] if e["test_set_sha256"] == fingerprint), None)


def _read_ledger(out_dir: Path) -> dict:
    path = out_dir / LEDGER_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"evaluations": []}


def _write_json(path: Path, data: dict) -> None:
    """Write next to the target, then rename: a crash never leaves half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=_json_default) + "\n", encoding="utf-8")
    tmp.replace(path)


def _jsonable(params: dict) -> dict:
    return json.loads(json.dumps(params, default=_json_default))


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    return str(value)


# --- printed reports ----------------------------------------------------------------------


def format_selection_report(metadata: dict, out_dir: Path, reports_dir: Path = DEFAULT_REPORTS_DIR) -> str:
    src, split, cv = metadata["training_data"], metadata["split"], metadata["cv"]
    lines = [
        f"training data: {src['database']}.sensor_readings | {src['rows']} rows | {src['failures']} failures"
        f" | latest ETL run {src['latest_success_etl_run_id']} | sha256 {src['data_sha256'][:12]}",
        f"dev set: {split['dev_rows']} rows ({split['dev_failures']} failures) | "
        f"test set: {split['test_rows']} rows ({split['test_failures']} failures)",
        "folds: same 5 stratified folds as python -m ml.train; validation udi fingerprints "
        + " ".join(h[:8] for h in cv["validation_udis_sha256"]),
        "",
        f"5-fold CV PR-AUC on the dev set (higher is better; random guessing ~ {split['dev_failures'] / split['dev_rows']:.3f})",
        f"  {'model':<24}{'weighting':<12}" + "".join(f"{'fold ' + str(i):>8}" for i in range(1, 6)) + f"{'mean':>9}{'std':>8}",
    ]
    for model_type, by_weighting in cv["comparison"].items():
        for weighting, result in by_weighting.items():
            label = "balanced" if weighting == "class_weight_balanced" else "none"
            mark = "  <- primary" if (model_type, weighting) == (metadata["model_type"], metadata["weighting"]) else ""
            lines.append(
                f"  {model_type:<24}{label:<12}" + "".join(f"{f['pr_auc']:>8.4f}" for f in result["folds"])
                + f"{result['mean']['pr_auc']:>9.4f}{result['std']['pr_auc']:>8.4f}{mark}"
            )
    best = cv["best_overall"]
    lines += [
        f"primary: {metadata['model_type']}, class_weight={metadata['class_weight']}"
        " (highest mean PR-AUC among the class-weighted candidates, ADR-007)",
        f"best overall: {best['model_type']}, {best['weighting']} (mean PR-AUC {best['pr_auc_mean']:.4f})",
        "",
        "threshold by expected cost (primary model, out-of-fold probabilities on the dev set, thresholds 0.01..0.99)",
        f"  {'FN:FP':<7}{'threshold':>10}{'TP':>6}{'FP':>6}{'FN':>6}{'TN':>7}{'recall':>9}{'precision':>11}"
        f"{'cost':>7}{'cost/reading':>14}",
    ]
    for ratio, row in sorted(metadata["thresholds_by_cost_ratio"].items(), key=lambda kv: int(kv[0].split(":")[0])):
        used = "  <- used" if ratio == f"{metadata['cost_ratio']['fn']}:1" else ""
        lines.append(
            f"  {ratio:<7}{row['threshold']:>10.2f}{row['tp']:>6}{row['fp']:>6}{row['fn']:>6}{row['tn']:>7}"
            f"{row['recall']:>9.4f}{row['precision']:>11.4f}{row['cost']:>7}{row['expected_cost']:>14.4f}{used}"
        )
    lines += ["", "threshold vs cost (every 0.05, plus each ratio's minimum; full table in the CSV below)",
              _curve_summary(metadata)]
    lines += ["", "comparison with the controls (out-of-fold on the dev set, cost at 10:1)", _control_table(metadata)]
    lines += [
        "",
        f"model file:    {out_dir / metadata['model_file']}",
        f"metadata file: {out_dir / (metadata['model_version'] + '.json')}",
        f"current model: {out_dir / CURRENT_FILE}",
        f"cost table:    {reports_dir / ('threshold-cost-' + metadata['model_version'] + '.csv')}",
    ]
    earlier = metadata.get("test_set_previously_used")
    if earlier:
        lines.append(
            f"WARNING: this test set was already evaluated for {earlier['model_version']} at {earlier['evaluated_at']}; "
            "the new model cannot be evaluated on it"
        )
    else:
        lines.append(f"test set: {split['test_rows']} rows, sealed; evaluate once with python -m ml.select --evaluate-test")
    return "\n".join(lines)


def _curve_summary(metadata: dict) -> str:
    minima: dict[float, list[str]] = {}
    for ratio, row in sorted(metadata["thresholds_by_cost_ratio"].items(), key=lambda kv: int(kv[0].split(":")[0])):
        minima.setdefault(row["threshold"], []).append(ratio)
    shown = sorted({round(t / 100, 2) for t in range(5, 100, 5)} | set(minima))
    lines = [f"  {'threshold':>9}{'TP':>6}{'FP':>6}{'FN':>6}" + "".join(f"{'cost ' + str(r) + ':1':>11}" for r in COST_RATIOS)]
    for row in metadata["cost_curve"]:
        if row["threshold"] not in shown:
            continue
        mark = f"  <- min {', '.join(minima[row['threshold']])}" if row["threshold"] in minima else ""
        lines.append(f"  {row['threshold']:>9.2f}{row['tp']:>6}{row['fp']:>6}{row['fn']:>6}"
                     + "".join(f"{row[f'cost_{r}_1']:>11}" for r in COST_RATIOS) + mark)
    return "\n".join(lines)


def _control_table(metadata: dict) -> str:
    primary = metadata["thresholds_by_cost_ratio"][f"{metadata['cost_ratio']['fn']}:1"]
    controls = metadata["controls"]
    rows = [
        (f"primary, min cost 10:1 ({SHORT_NAMES[metadata['model_type']]})",
         {**primary, "pr_auc": metadata["cv"]["primary"]["pr_auc_mean"]}),
        (f"precision >= {controls['precision_floor']['min_precision']} (D13-B)", controls["precision_floor"]),
        ("raw features only (D15-B)", controls["raw_features_only"]),
        ("SPC +-3 sigma (D16)", controls["spc_3sigma"]),
    ]
    lines = [f"  {'method':<34}{'PR-AUC':>8}{'threshold':>11}{'recall':>9}{'precision':>11}{'FN':>6}{'FP':>6}{'cost 10:1':>11}"]
    for name, row in rows:
        if row.get("threshold") is None and row.get("tp") is None:
            lines.append(f"  {name:<34}{'-':>8}{'(none)':>11}   no threshold reaches the floor")
            continue
        pr_auc = "N/A" if row["pr_auc"] is None else f"{row['pr_auc']:.4f}"
        threshold = "+-3 sigma" if row["threshold"] is None else f"{row['threshold']:.2f}"
        lines.append(
            f"  {name:<34}{pr_auc:>8}{threshold:>11}{row['recall']:>9.4f}{row['precision']:>11.4f}"
            f"{row['fn']:>6}{row['fp']:>6}{row['cost']:>11}"
        )
    return "\n".join(lines)


def format_test_report(metadata: dict) -> str:
    r = metadata["test_result"]
    lines = [
        f"final-test set, evaluated once: {metadata['model_version']} at {r['evaluated_at']}",
        f"  test set: {r['rows']} rows ({r['failures']} failures), never used for any choice",
        f"  PR-AUC: {r['pr_auc']:.4f}   (CV mean on the dev set: {metadata['cv']['primary']['pr_auc_mean']:.4f})",
        f"  threshold {r['threshold']:.2f} (cost {r['cost_ratio']}):",
        f"    TP {r['tp']}  FP {r['fp']}  FN {r['fn']}  TN {r['tn']}",
        f"    recall {r['recall']:.4f}  precision {r['precision']:.4f}  cost {r['cost']}  cost/reading {r['expected_cost']:.4f}",
        "  at the other cost ratios' thresholds:",
    ]
    for ratio, row in sorted(r["by_cost_ratio"].items(), key=lambda kv: int(kv[0].split(":")[0])):
        lines.append(
            f"    {ratio:<6} threshold {row['threshold']:.2f}: TP {row['tp']} FP {row['fp']} FN {row['fn']} TN {row['tn']}"
            f"  recall {row['recall']:.4f}  precision {row['precision']:.4f}  cost {row['cost']}"
        )
    lines.append("recorded in the model metadata and in test-set-ledger.json next to it; a second evaluation is refused")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from common.config import load_mysql_settings
    from common.db import connect

    parser = argparse.ArgumentParser(description="Compare models, pick the primary one and its cost-based threshold.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help=f"folder for the model, its metadata and current.json (default: {DEFAULT_OUT_DIR})")
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR,
                        help=f"folder for the threshold-vs-cost CSV (default: {DEFAULT_REPORTS_DIR})")
    parser.add_argument("--evaluate-test", action="store_true",
                        help="score the current model on the final-test set, once (refused the second time)")
    args = parser.parse_args(argv)

    conn = connect(load_mysql_settings())
    try:
        if args.evaluate_test:
            report = format_test_report(evaluate_test(conn, args.out_dir))
        else:
            report = format_selection_report(select(conn, args.out_dir, reports_dir=args.reports_dir),
                                             args.out_dir, args.reports_dir)
    except TestSetAlreadyUsed as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return REFUSED
    except (NoTrainingData, NoCurrentModel, DataChanged) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
