"""Cross-validation on the development set, scored for imbalanced data (D13).

PR-AUC (average precision) is the headline: it scores the ranking of the
probabilities without picking a threshold. ROC-AUC is kept next to it only to show
how much kinder it is on rare positives. Recall, precision and accuracy need a
threshold; 0.5 is used here only as a placeholder, ticket 06 picks the real one by
expected cost. Accuracy is reported next to "always predict normal" to show why it
misleads: with ~3.4% failures, a model that never raises an alarm already scores ~0.966.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import accuracy_score, average_precision_score, precision_score, recall_score, roc_auc_score

DEFAULT_THRESHOLD = 0.5
METRICS = ["pr_auc", "roc_auc", "recall", "precision", "accuracy", "all_normal_accuracy"]

Folds = Sequence[tuple[np.ndarray, np.ndarray]]


def cross_validate_pipeline(
    pipeline, X: pd.DataFrame, y: np.ndarray, folds: Folds, *, udis: np.ndarray, threshold: float = DEFAULT_THRESHOLD
) -> dict:
    """Fit a fresh copy of `pipeline` on each fold's training part, score its validation part.

    `folds` is a fixed list of (train indices, validation indices), computed once by
    the caller, so every model compared on it sees exactly the same rows. `udis`
    labels the rows; each fold records a fingerprint of its validation udis, so two
    results can be checked to come from the same folds.

    Returns {"folds": [per-fold metrics], "mean": {...}, "std": {...}}.
    """
    y = np.asarray(y)
    udis = np.asarray(udis)
    folds_out = []
    for number, (train_idx, val_idx) in enumerate(folds, start=1):
        model = clone(pipeline).fit(X.iloc[train_idx], y[train_idx])
        proba = model.predict_proba(X.iloc[val_idx])[:, 1]
        y_val = y[val_idx]
        predicted = (proba >= threshold).astype(int)
        folds_out.append({
            "fold": number,
            "rows": int(len(val_idx)),
            "failures": int(y_val.sum()),
            "pr_auc": float(average_precision_score(y_val, proba)),
            # Shown for contrast only: on rare positives it looks good far too easily.
            "roc_auc": float(roc_auc_score(y_val, proba)),
            "recall": float(recall_score(y_val, predicted, zero_division=0)),
            "precision": float(precision_score(y_val, predicted, zero_division=0)),
            "accuracy": float(accuracy_score(y_val, predicted)),
            # The do-nothing baseline: never raise an alarm.
            "all_normal_accuracy": float(accuracy_score(y_val, np.zeros_like(y_val))),
            "validation_udis_sha256": _udis_sha256(udis[val_idx]),
        })
    table = pd.DataFrame(folds_out)[METRICS]
    return {
        "folds": folds_out,
        "mean": {m: float(table[m].mean()) for m in METRICS},
        "std": {m: float(table[m].std(ddof=0)) for m in METRICS},
    }


def _udis_sha256(udis: np.ndarray) -> str:
    return hashlib.sha256(",".join(str(u) for u in sorted(int(u) for u in udis)).encode()).hexdigest()


def out_of_fold_predictions(estimator, X: pd.DataFrame, y: np.ndarray, folds: Folds, *, proba: bool = True) -> np.ndarray:
    """One prediction per row, each made by a copy of `estimator` that never saw that row.

    Same folds as cross_validate_pipeline. proba=True gives the failure probability
    (predict_proba[:, 1]); proba=False gives the estimator's own 0/1 output (predict),
    for rules without probabilities such as the SPC +-3 sigma control.
    """
    y = np.asarray(y)
    out = np.full(len(y), np.nan)
    for train_idx, val_idx in folds:
        model = clone(estimator).fit(X.iloc[train_idx], y[train_idx])
        out[val_idx] = model.predict_proba(X.iloc[val_idx])[:, 1] if proba else model.predict(X.iloc[val_idx])
    if np.isnan(out).any():
        raise ValueError("the folds do not cover every row exactly once")
    return out
