"""Training command: baseline logistic regression from MySQL to a saved Pipeline.

    python -m ml.train [--out-dir models]

Steps (D13, D14, D15, D17, D18, D19):
1. Read every row of sensor_readings (ml/data.py) and record where it came from.
2. Split once, stratified 80/20 with seed 42, into a development set and a final-test
   set. The final-test set is sealed: only its size is recorded; no model ever sees
   it here (ticket 06 evaluates on it, once).
3. On the development set, 5-fold stratified cross-validation of two variants on the
   same folds: class_weight="balanced" and no weighting (ADR-007).
4. Refit the class-weighted variant on the whole development set and save
   models/<version>.joblib (feature step + scaler + model in one Pipeline, ADR-008)
   with models/<version>.json (metadata).
D18-A: every row is kept, including the failures without a failure mode.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

import joblib
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.data import (
    CV_SPLITS, SEED, TARGET, TEST_SIZE, cv_folds, data_sha256, describe_source, load_training_data, split_dev_test,
)
from ml.evaluate import DEFAULT_THRESHOLD, METRICS, cross_validate_pipeline
from ml.features import FEATURE_NAMES, RAW_COLUMNS, FeatureBuilder

DEFAULT_OUT_DIR = Path("models")
MAX_ITER = 1000  # lbfgs converges in well under this on standardised features
# Variant name -> class_weight. The first one is the final model (D14, ADR-007).
VARIANTS = {"class_weight_balanced": "balanced", "no_weighting": None}
FINAL_VARIANT = "class_weight_balanced"
FINAL_REASON = (
    "D14/ADR-007: class weights are the chosen imbalance treatment, no weighting is the control. "
    "Both CV PR-AUC means are recorded here; docs/experiments.md discusses the comparison."
)


class NoTrainingData(RuntimeError):
    """sensor_readings is empty: run the ETL first."""


def build_pipeline(class_weight: str | None) -> Pipeline:
    """Raw readings in, failure probability out: feature step, scaling, logistic regression."""
    return Pipeline([
        ("features", FeatureBuilder()),
        ("scale", StandardScaler()),
        ("model", LogisticRegression(class_weight=class_weight, max_iter=MAX_ITER)),
    ])


def train(conn, out_dir: Path, *, now: datetime | None = None) -> dict:
    """Run steps 1-4 on `conn`'s database and return the metadata that was saved."""
    now = now or datetime.now().astimezone()
    df = load_training_data(conn)
    source = describe_source(conn)  # same transaction as the read: same snapshot
    if df.empty:
        raise NoTrainingData("no rows in sensor_readings; load data first: python -m etl.load data/raw/ai4i2020.csv")

    dev, test = split_dev_test(df)
    X, y = dev[RAW_COLUMNS], dev[TARGET].to_numpy()
    folds = list(cv_folds().split(X, y))  # computed once, shared by every variant
    cv_results = {
        name: cross_validate_pipeline(build_pipeline(weight), X, y, folds, udis=dev["udi"].to_numpy())
        for name, weight in VARIANTS.items()
    }
    final = build_pipeline(VARIANTS[FINAL_VARIANT]).fit(X, y)

    version = f"baseline-logreg-{now:%Y%m%d-%H%M%S}"
    metadata = {
        "model_version": version,
        "model_type": "logistic_regression",
        "created_at": now.isoformat(timespec="seconds"),
        "model_file": f"{version}.joblib",
        "target": TARGET,
        "raw_input_columns": list(RAW_COLUMNS),
        "features": list(FEATURE_NAMES),
        "seed": SEED,
        "test_set_evaluated": False,
        "split": {
            "method": "stratified random split on machine_failure, rows sorted by udi first (D17)",
            "test_size": TEST_SIZE,
            "dev_rows": len(dev),
            "dev_failures": int(dev[TARGET].sum()),
            "test_rows": len(test),
            "test_failures": int(test[TARGET].sum()),
            "test_set_evaluated": False,
        },
        "cv": {
            "on": "development set only",
            "method": "StratifiedKFold",
            "n_splits": CV_SPLITS,
            "shuffle": True,
            "random_state": SEED,
            "threshold": DEFAULT_THRESHOLD,
            "threshold_note": "placeholder for recall/precision/accuracy; ticket 06 picks the threshold by expected cost (D13)",
            "results": cv_results,
        },
        "final_model": {
            "variant": FINAL_VARIANT,
            "class_weight": VARIANTS[FINAL_VARIANT],
            "fitted_on": "whole development set",
            "fitted_rows": len(dev),
            "reason": FINAL_REASON,
            "cv_pr_auc_mean": {name: result["mean"]["pr_auc"] for name, result in cv_results.items()},
            "max_iter": MAX_ITER,
            "converged_in_iterations": int(final.named_steps["model"].n_iter_[0]),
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
    (out_dir / f"{version}.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def format_report(metadata: dict, out_dir: Path) -> str:
    """What the command prints: data, split, the two CV tables and where the files are."""
    src, split, cv = metadata["training_data"], metadata["split"], metadata["cv"]
    lines = [
        f"training data: {src['database']}.sensor_readings | {src['rows']} rows | {src['failures']} failures"
        f" | latest ETL run {src['latest_success_etl_run_id']} | sha256 {src['data_sha256'][:12]}",
        f"D18-A: all rows kept ({metadata['label_noise']['failure_without_mode_rows']} failures without a failure mode)",
        f"split (stratified, seed {metadata['seed']}):",
        f"  dev set:  {split['dev_rows']} rows ({split['dev_failures']} failures)",
        f"  test set: {split['test_rows']} rows ({split['test_failures']} failures), sealed: not evaluated (ticket 06)",
        "",
        f"{cv['n_splits']}-fold stratified CV on the dev set, same folds for both variants"
        f" (recall/precision/accuracy at threshold {cv['threshold']}; ticket 06 picks the threshold)",
    ]
    titles = {"class_weight_balanced": "class_weight=balanced", "no_weighting": "no weighting (control)"}
    for name, result in cv["results"].items():
        lines += ["", titles.get(name, name), _table(result)]
    lines += [
        "",
        "accuracy vs always normal: a model that never raises an alarm already gets the 'always normal' accuracy.",
        "",
        f"final model: {metadata['final_model']['variant']}, refit on all {metadata['final_model']['fitted_rows']} dev rows",
        f"model file:    {out_dir / metadata['model_file']}",
        f"metadata file: {out_dir / (metadata['model_version'] + '.json')}",
    ]
    return "\n".join(lines)


def _table(result: dict) -> str:
    header = f"  {'fold':<5}{'rows':>6}{'fail':>6}{'PR-AUC':>9}{'ROC-AUC':>9}{'recall':>9}{'precision':>11}{'accuracy':>10}{'always normal':>15}"
    rows = [header]
    for f in result["folds"]:
        rows.append(f"  {f['fold']:<5}{f['rows']:>6}{f['failures']:>6}" + _metrics(f))
    rows.append(f"  {'mean':<17}" + _metrics(result["mean"]))
    rows.append(f"  {'std':<17}" + _metrics(result["std"]))
    return "\n".join(rows)


def _metrics(m: dict) -> str:
    widths = dict(zip(METRICS, (9, 9, 9, 11, 10, 15)))
    return "".join(f"{m[name]:>{widths[name]}.4f}" for name in METRICS)


def main(argv: list[str] | None = None) -> int:
    from common.config import load_mysql_settings
    from common.db import connect

    parser = argparse.ArgumentParser(description="Train the baseline logistic regression from MySQL.")
    parser.add_argument(
        "--out-dir", type=Path, default=DEFAULT_OUT_DIR,
        help=f"folder for <version>.joblib and <version>.json (default: {DEFAULT_OUT_DIR})",
    )
    args = parser.parse_args(argv)

    conn = connect(load_mysql_settings())
    try:
        metadata = train(conn, args.out_dir)
    except NoTrainingData as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(format_report(metadata, args.out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
