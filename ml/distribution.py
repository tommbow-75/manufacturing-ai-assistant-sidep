"""Feature-distribution baseline saved in the model metadata, for drift detection (D21, ticket 08).

For each column of the training data: cut points at the 10%, 20%, ..., 90% quantiles,
taken as real data values (numpy method "lower"), duplicates dropped; and the share of
training rows in each bin. Bins are right-closed and open at both ends:

    (-inf, c1], (c1, c2], ..., (ck, +inf)        -> len(cuts) + 1 proportions

Ticket 08 bins the live inputs with bin_proportions() and the same cuts, then compares
the two lists of proportions with PSI. Two consequences to handle there:
- a discrete column (the quality_type 0/1 columns) gets fewer cuts than 9;
- a bin can hold 0% of the training rows (e.g. the bin above a 0/1 column's maximum),
  so PSI needs a small epsilon before taking log(actual / expected). Such a bin is also
  useful: live values above the training maximum land there and push PSI up.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

N_BINS = 10
METHOD = "deciles of the training values (numpy quantile method 'lower'), duplicates dropped; " \
         "right-closed bins (-inf, c1], (c1, c2], ..., (ck, +inf)"


def bin_proportions(values, cuts: Sequence[float]) -> list[float]:
    """Share of `values` in each right-closed bin defined by `cuts` (len(cuts) + 1 numbers)."""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        raise ValueError("no values to bin")
    index = np.searchsorted(np.asarray(cuts, dtype=float), v, side="left")
    counts = np.bincount(index, minlength=len(cuts) + 1)
    return [float(c) for c in counts / v.size]


def feature_distribution(frame: pd.DataFrame, n_bins: int = N_BINS) -> dict:
    """{column: {"cuts": [...], "proportions": [...]}} for every column of `frame`."""
    quantiles = [i / n_bins for i in range(1, n_bins)]
    out = {}
    for column in frame.columns:
        values = frame[column].to_numpy(dtype=float)
        cuts = [_plain(c) for c in np.unique(np.quantile(values, quantiles, method="lower"))]
        out[str(column)] = {"cuts": cuts, "proportions": bin_proportions(values, cuts)}
    return out


def _plain(value: float) -> float | int:
    """JSON-friendly number: whole numbers stay ints (tool wear, rpm, 0/1 columns)."""
    value = float(value)
    return int(value) if value.is_integer() else value
