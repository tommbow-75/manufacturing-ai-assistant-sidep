"""Settings loader: every module reads its connection settings through here.

Rules kept in one place:
- Values come from environment variables. For local runs, a .env file at the
  project root fills them in (variables that are already set win).
- Required values must be present and non-empty, otherwise MissingSettingError
  names every missing variable at once.
- No secret has a default value in code.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from dotenv import load_dotenv

DEFAULT_MYSQL_PORT = 3306


class MissingSettingError(RuntimeError):
    """One or more required environment variables are missing or empty."""

    def __init__(self, names: list[str]):
        self.names = names
        super().__init__(
            "Missing required setting(s): "
            + ", ".join(names)
            + ". Copy .env.example to .env and fill them in."
        )


@dataclass(frozen=True)
class MySQLSettings:
    host: str
    port: int
    user: str
    password: str = field(repr=False)  # keep secrets out of logs and tracebacks
    database: str | None = None


def load_mysql_settings(env: Mapping[str, str] | None = None, *, test: bool = False) -> MySQLSettings:
    """Settings for the application account (MYSQL_USER).

    test=True points at MYSQL_TEST_DATABASE instead of MYSQL_DATABASE.
    Pass `env` in unit tests; leave it None to read the real environment.
    """
    env = _environment(env)
    db_var = "MYSQL_TEST_DATABASE" if test else "MYSQL_DATABASE"
    values = _require(env, ["MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD", db_var])
    return MySQLSettings(
        host=values["MYSQL_HOST"],
        port=_port(env),
        user=values["MYSQL_USER"],
        password=values["MYSQL_PASSWORD"],
        database=values[db_var],
    )


def load_mysql_root_settings(env: Mapping[str, str] | None = None) -> MySQLSettings:
    """Settings for the MySQL root account. Only admin scripts should use this."""
    env = _environment(env)
    values = _require(env, ["MYSQL_HOST", "MYSQL_ROOT_PASSWORD"])
    return MySQLSettings(
        host=values["MYSQL_HOST"],
        port=_port(env),
        user="root",
        password=values["MYSQL_ROOT_PASSWORD"],
    )


def _environment(env: Mapping[str, str] | None) -> Mapping[str, str]:
    if env is not None:
        return env
    load_dotenv()  # finds .env by walking up from this file; never overrides set variables
    return os.environ


def _require(env: Mapping[str, str], names: list[str]) -> dict[str, str]:
    missing = [name for name in names if not env.get(name, "").strip()]
    if missing:
        raise MissingSettingError(missing)
    return {name: env[name].strip() for name in names}


def _port(env: Mapping[str, str]) -> int:
    raw = env.get("MYSQL_PORT", "").strip()
    if not raw:
        return DEFAULT_MYSQL_PORT
    try:
        port = int(raw)
    except ValueError:
        raise ValueError(f"MYSQL_PORT must be an integer, got {raw!r}") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"MYSQL_PORT must be between 1 and 65535, got {port}")
    return port
