"""Simulated columns that AI4I does not have: machine_id and reading_ts.

SIMULATED DATA. Rules are fixed and reproducible (D3, ADR-003, docs/schema.md section 4).
Only new columns are derived; no sensor value or failure label is changed.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

SEED = 42
START_TS = datetime(2026, 10, 1, 0, 0)
MACHINE_COUNT = 10
DRIFT_MACHINE = 3          # the machine whose yield "drops" in the demo scenario
DRIFT_START_UDI = 5000     # from day 4 on (udi is minutes since START_TS)
DRIFT_MAX_P = 0.4          # probability reached at the last record
LAST_UDI = 10000


@dataclass(frozen=True)
class SimulatedFields:
    machine_id: int
    reading_ts: datetime


def simulate_fields(udi: int, machine_failure: bool) -> SimulatedFields:
    """Derive the simulated columns for one record from its own values only."""
    rng = _row_rng(udi)
    if machine_failure and udi > DRIFT_START_UDI and rng.random() < _drift_probability(udi):
        machine_id = DRIFT_MACHINE
    else:
        machine_id = rng.randint(1, MACHINE_COUNT)
    return SimulatedFields(machine_id=machine_id, reading_ts=START_TS + timedelta(minutes=udi - 1))


def _drift_probability(udi: int) -> float:
    """Linear ramp from 0 at DRIFT_START_UDI to DRIFT_MAX_P at LAST_UDI."""
    return DRIFT_MAX_P * (udi - DRIFT_START_UDI) / (LAST_UDI - DRIFT_START_UDI)


def _row_rng(udi: int) -> random.Random:
    """A random generator owned by this row alone.

    Seeded from the string "SEED:udi": string seeds are hashed with SHA-512, so the
    sequence is identical on every run and machine (unlike hash(), which is salted
    per process). Because no generator is shared, one row being removed or fixed
    can never shift the values of the others.
    """
    return random.Random(f"{SEED}:{udi}")
