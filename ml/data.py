"""Training data: read it from MySQL, split it once into development and final-test sets (D17).

The split is the contract with ticket 06: both tickets call split_dev_test() with the
same seed and get the same rows, and cv_folds() gives the same cross-validation folds
on the development set. The final-test set is only ever touched in 06, once.
"""

from __future__ import annotations

import hashlib

import pandas as pd
from pymysql.connections import Connection
from sklearn.model_selection import StratifiedKFold, train_test_split

from ml.features import RAW_COLUMNS

SEED = 42
TEST_SIZE = 0.2
CV_SPLITS = 5
TARGET = "machine_failure"
# What load_training_data returns: the key, the raw readings the Pipeline takes, the label.
# Failure modes, machine_id, product_id and reading_ts are not even read (no leakage by accident).
TRAINING_COLUMNS = ["udi", *RAW_COLUMNS, TARGET]
_DTYPES = {
    "udi": "int64",
    "quality_type": "str",
    "air_temp_k": "float64",            # DECIMAL(5,1) arrives as decimal.Decimal
    "process_temp_k": "float64",
    "rotational_speed_rpm": "int64",
    "torque_nm": "float64",
    "tool_wear_min": "int64",
    TARGET: "int64",                    # BOOLEAN is TINYINT(1)
}


def load_training_data(conn: Connection) -> pd.DataFrame:
    """Every row of sensor_readings with TRAINING_COLUMNS, ordered by udi, with numeric dtypes.

    Built from a plain cursor: pandas.read_sql only supports SQLAlchemy connections
    and warns on a raw PyMySQL one.
    """
    with conn.cursor() as cur:
        cur.execute(f"SELECT {', '.join(TRAINING_COLUMNS)} FROM sensor_readings ORDER BY udi")
        rows = cur.fetchall()
    return pd.DataFrame(list(rows), columns=TRAINING_COLUMNS).astype(_DTYPES)


def describe_source(conn: Connection) -> dict:
    """Where the training data came from, for the model metadata.

    Call it on the same connection and in the same transaction as load_training_data:
    under MySQL's default REPEATABLE READ both then read the same snapshot, so the
    run id and counts describe exactly the rows that were trained on.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT DATABASE()")
        (database,) = cur.fetchone()
        cur.execute("SELECT MAX(run_id) FROM etl_runs WHERE status = 'success'")
        (latest_run_id,) = cur.fetchone()
        # D18 category 1: failure flagged, but none of the five failure modes.
        cur.execute(
            "SELECT COUNT(*) FROM sensor_readings "
            "WHERE machine_failure = 1 AND twf + hdf + pwf + osf + rnf = 0"
        )
        (failure_without_mode,) = cur.fetchone()
    return {
        "database": database,
        "latest_success_etl_run_id": latest_run_id,
        "failure_without_mode_rows": int(failure_without_mode),
    }


def data_sha256(df: pd.DataFrame) -> str:
    """Fingerprint of the training rows (sorted by udi): same data, same hash."""
    text = df.sort_values("udi").to_csv(index=False, lineterminator="\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_dev_test(df: pd.DataFrame, *, test_size: float = TEST_SIZE, seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(development set, final-test set): stratified on machine_failure, reproducible.

    The rows are sorted by udi first, so the result depends only on the data and the
    seed, never on the order the rows arrived in. Both parts come back sorted by udi
    with a fresh 0..n-1 index.
    """
    ordered = df.sort_values("udi", kind="stable").reset_index(drop=True)
    dev, test = train_test_split(ordered, test_size=test_size, random_state=seed, stratify=ordered[TARGET])
    return _by_udi(dev), _by_udi(test)


def cv_folds(seed: int = SEED) -> StratifiedKFold:
    """The cross-validation scheme for the development set (D14): stratified 5-fold, shuffled."""
    return StratifiedKFold(n_splits=CV_SPLITS, shuffle=True, random_state=seed)


def _by_udi(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values("udi", kind="stable").reset_index(drop=True)
