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
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_MYSQL_PORT = 3306
DEFAULT_MODEL_DIR = "models"
DEFAULT_PREDICT_MAX_BATCH = 1000
DEFAULT_DRIFT_WINDOW = 500       # /metrics compares the latest 500 predictions with training
DEFAULT_DRIFT_MIN_SAMPLES = 200  # fewer than this: "insufficient_data" instead of a PSI
DEFAULT_API_URL = "http://127.0.0.1:8000"  # where the dashboard finds the prediction API
DEFAULT_RISK_CACHE_TTL_S = 300   # the dashboard re-scores the machines at most every 5 minutes
DEFAULT_QDRANT_URL = "http://127.0.0.1:6333"       # the qdrant compose service, seen from the host
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"  # the ollama compose service, seen from the host
# D24 (provisional): IBM granite-embedding, multilingual 278M. The bare name or :latest is
# the 30M English-only model (docs/embedding-research.md).
DEFAULT_EMBEDDING_MODEL = "granite-embedding:278m"
# "fake": a deterministic character n-gram hash, no model needed (tests, cloud demos);
# its scores have no semantic meaning.
EMBEDDING_PROVIDERS = ("ollama", "fake")
# SOP chunking methods (rag.chunking.CHUNKERS; a unit test keeps the two in step). search_sop,
# rag.index and rag.search use SOP_CHUNKING, default fixed: it won the evaluation of ticket 12
# with granite-embedding:278m (docs/retrieval-eval.md section 6).
CHUNKING_METHODS = ("fixed", "heading")
DEFAULT_MCP_LOG_DIR = "logs"     # MCP tool call logs; relative paths start at the project root

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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


def load_mysql_readonly_settings(env: Mapping[str, str] | None = None, *, test: bool = False) -> MySQLSettings:
    """Settings for the read-only account the MCP tools query with (D31, ADR-011).

    Same host and database as the application account, but its own user and password:
    it may only SELECT from the whitelisted tables. There is deliberately no fallback to
    MYSQL_USER, which can write. test=True points at MYSQL_TEST_DATABASE.
    """
    env = _environment(env)
    db_var = "MYSQL_TEST_DATABASE" if test else "MYSQL_DATABASE"
    values = _require(env, ["MYSQL_HOST", "MYSQL_READONLY_USER", "MYSQL_READONLY_PASSWORD", db_var])
    return MySQLSettings(
        host=values["MYSQL_HOST"],
        port=_port(env),
        user=values["MYSQL_READONLY_USER"],
        password=values["MYSQL_READONLY_PASSWORD"],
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


@dataclass(frozen=True)
class ApiSettings:
    model_dir: Path        # folder holding current.json, written by python -m ml.select
    max_batch_size: int    # most readings one POST /predict may carry
    # Where predictions are logged and /metrics reads them (ticket 08): the application
    # database. None: nothing is logged and /metrics answers 503; /predict works as before.
    prediction_log_db: MySQLSettings | None = None
    drift_window: int = DEFAULT_DRIFT_WINDOW            # latest N predictions /metrics compares
    drift_min_samples: int = DEFAULT_DRIFT_MIN_SAMPLES  # below this, no PSI is reported


def load_api_settings(env: Mapping[str, str] | None = None) -> ApiSettings:
    """Settings for the prediction API. The API starts without any database setting: the
    prediction log is then off. Everything else has a default."""
    env = _environment(env)
    model_dir = env.get("MODEL_DIR", "").strip() or DEFAULT_MODEL_DIR
    try:
        log_db = load_mysql_settings(env)
    except MissingSettingError:
        log_db = None
    window = _positive_int(env, "DRIFT_WINDOW", DEFAULT_DRIFT_WINDOW)
    min_samples = _positive_int(env, "DRIFT_MIN_SAMPLES", DEFAULT_DRIFT_MIN_SAMPLES)
    if min_samples > window:
        raise ValueError(f"DRIFT_MIN_SAMPLES ({min_samples}) cannot exceed DRIFT_WINDOW ({window})")
    return ApiSettings(
        model_dir=Path(model_dir), max_batch_size=_max_batch(env),
        prediction_log_db=log_db, drift_window=window, drift_min_samples=min_samples,
    )


@dataclass(frozen=True)
class DashboardSettings:
    api_url: str            # prediction API base URL, no trailing slash
    risk_cache_ttl_s: int   # how long the machine-status risk scores are reused
    # Where the dashboard reads readings and failure history: the application database.
    # None: the database sections show "not configured", the drift section still works.
    db: MySQLSettings | None = None


def load_dashboard_settings(env: Mapping[str, str] | None = None) -> DashboardSettings:
    """Settings for the monitoring dashboard (ticket 09). Everything has a default except
    the database, which may be missing: the page then shows why, section by section."""
    env = _environment(env)
    api_url = (env.get("API_URL", "").strip() or DEFAULT_API_URL).rstrip("/")
    try:
        db = load_mysql_settings(env)
    except MissingSettingError:
        db = None
    ttl = _positive_int(env, "DASHBOARD_RISK_TTL_S", DEFAULT_RISK_CACHE_TTL_S)
    return DashboardSettings(api_url=api_url, risk_cache_ttl_s=ttl, db=db)


@dataclass(frozen=True)
class RagSettings:
    qdrant_url: str          # no trailing slash
    embedding_provider: str  # one of EMBEDDING_PROVIDERS
    embedding_model: str     # Ollama model name; ignored by the fake provider
    ollama_base_url: str     # no trailing slash
    # search_sop drops chunks scoring below this cosine (D33). Calibrated by the owner with
    # python -m rag.evaluate (ticket 12) for the chosen model; None until filled in.
    sop_min_score: float | None = None
    # Which index (collection) search_sop, rag.index and rag.search use: one of CHUNKING_METHODS.
    sop_chunking: str = CHUNKING_METHODS[0]


def load_rag_settings(env: Mapping[str, str] | None = None) -> RagSettings:
    """Settings for SOP indexing and search (ticket 11). Nothing is secret, everything has a
    default: changing the embedding model at the D24/D40 checkpoint is a .env change only."""
    env = _environment(env)
    provider = env.get("EMBEDDING_PROVIDER", "").strip().lower() or EMBEDDING_PROVIDERS[0]
    if provider not in EMBEDDING_PROVIDERS:
        raise ValueError(f"EMBEDDING_PROVIDER must be one of {', '.join(EMBEDDING_PROVIDERS)}, "
                         f"got {env['EMBEDDING_PROVIDER'].strip()!r}")
    return RagSettings(
        qdrant_url=(env.get("QDRANT_URL", "").strip() or DEFAULT_QDRANT_URL).rstrip("/"),
        embedding_provider=provider,
        embedding_model=env.get("EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL,
        ollama_base_url=(env.get("OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_BASE_URL).rstrip("/"),
        sop_min_score=_min_score(env),
        sop_chunking=_chunking(env),
    )


def _chunking(env: Mapping[str, str]) -> str:
    value = env.get("SOP_CHUNKING", "").strip().lower() or CHUNKING_METHODS[0]
    if value not in CHUNKING_METHODS:
        raise ValueError(f"SOP_CHUNKING must be one of {', '.join(CHUNKING_METHODS)}, "
                         f"got {env['SOP_CHUNKING'].strip()!r}")
    return value


def _min_score(env: Mapping[str, str]) -> float | None:
    raw = env.get("SOP_MIN_SCORE", "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not -1 <= value <= 1:  # also false for nan
        raise ValueError(f"SOP_MIN_SCORE must be a number between -1 and 1 (a cosine score), got {raw!r}")
    return value


@dataclass(frozen=True)
class McpSettings:
    # Account query_sql and predict_machine_risk read with. None: the server still starts
    # (Claude Desktop shows a server that fails to start with little detail) and the tools
    # answer with the reason.
    readonly_db: MySQLSettings | None
    unavailable_reason: str | None
    log_dir: Path  # one <tool>.log file per tool, JSON lines
    # Prediction API both predict tools call (ticket 14, D32); no trailing slash.
    api_url: str = DEFAULT_API_URL
    # Qdrant, embedding model and SOP_MIN_SCORE of search_sop (ticket 15). None: the tool
    # answers with rag_unavailable_reason (a bad EMBEDDING_PROVIDER or SOP_MIN_SCORE).
    rag: RagSettings | None = None
    rag_unavailable_reason: str | None = None


def load_mcp_settings(env: Mapping[str, str] | None = None) -> McpSettings:
    """Settings for the MCP server (tickets 13-15). Nothing is required to start: a tool
    whose settings are missing or invalid answers every call with the reason."""
    env = _environment(env)
    try:
        db, reason = load_mysql_readonly_settings(env), None
    except MissingSettingError as exc:
        db, reason = None, str(exc)
    log_dir = Path(env.get("MCP_LOG_DIR", "").strip() or DEFAULT_MCP_LOG_DIR)
    if not log_dir.is_absolute():
        log_dir = PROJECT_ROOT / log_dir
    try:
        rag, rag_reason = load_rag_settings(env), None
    except ValueError as exc:
        rag, rag_reason = None, str(exc)
    return McpSettings(
        readonly_db=db, unavailable_reason=reason, log_dir=log_dir,
        api_url=(env.get("API_URL", "").strip() or DEFAULT_API_URL).rstrip("/"),
        rag=rag, rag_unavailable_reason=rag_reason,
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


def _max_batch(env: Mapping[str, str]) -> int:
    return _positive_int(env, "PREDICT_MAX_BATCH", DEFAULT_PREDICT_MAX_BATCH)


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None
    if value < 1:
        raise ValueError(f"{name} must be at least 1, got {value}")
    return value
