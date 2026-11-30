"""Shared fixtures and the auto-skip rules for tests that need outside services.

Markers (registered in pytest.ini):
  integration  needs the MySQL test database. Skipped when it is unreachable,
               unless REQUIRE_INTEGRATION=1 (set in CI): then the run stops
               with an error, so CI can never go green by skipping everything.
  ollama       skipped unless OLLAMA_BASE_URL is set.
  qdrant       skipped unless QDRANT_URL is set.
  claude       skipped unless ANTHROPIC_API_KEY is set.
"""

from __future__ import annotations

import os

import pymysql
import pytest
from dotenv import load_dotenv

from common.config import MissingSettingError, load_mysql_settings
from common.db import connect


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    load_dotenv()
    skip_reasons: dict[str, str] = {}

    if any(item.get_closest_marker("integration") for item in items):
        reason = _mysql_unavailable_reason()
        if reason and os.environ.get("REQUIRE_INTEGRATION") == "1":
            raise pytest.UsageError(f"REQUIRE_INTEGRATION=1 but MySQL is not available: {reason}")
        if reason:
            skip_reasons["integration"] = f"MySQL not available: {reason}"
    if not os.environ.get("OLLAMA_BASE_URL"):
        skip_reasons["ollama"] = "OLLAMA_BASE_URL is not set"
    if not os.environ.get("QDRANT_URL"):
        skip_reasons["qdrant"] = "QDRANT_URL is not set"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        skip_reasons["claude"] = "ANTHROPIC_API_KEY is not set"

    for item in items:
        for marker, reason in skip_reasons.items():
            if item.get_closest_marker(marker):
                item.add_marker(pytest.mark.skip(reason=reason))


def _mysql_unavailable_reason() -> str | None:
    """None when the test database accepts a connection, otherwise why not."""
    try:
        conn = connect(load_mysql_settings(test=True), connect_timeout=2)
    except MissingSettingError as exc:
        return str(exc)
    except pymysql.err.MySQLError as exc:
        return f"cannot connect to the test database ({exc})"
    conn.close()
    return None


@pytest.fixture(scope="session")
def trained_small_model():
    """The small logistic Pipeline of model_fixtures.py, trained once per test run."""
    from model_fixtures import small_model

    return small_model()


@pytest.fixture
def mysql_test_conn():
    """A connection to the test database (MYSQL_TEST_DATABASE), closed after the test."""
    conn = connect(load_mysql_settings(test=True))
    yield conn
    conn.close()
