"""Create (or re-create) the integration-test database.

    python -m scripts.setup_test_db

Uses the root account, only here, to:
1. drop and re-create MYSQL_TEST_DATABASE (default name: factory_test),
2. grant the application account (MYSQL_USER) full rights on that database only,
3. load every db/init/*.sql file, in file-name order, exactly what the MySQL container
   runs on its first start, so the test database always matches production,
4. create the read-only account of query_sql (MYSQL_READONLY_USER) if it does not exist,
   set its password, and grant it SELECT on the whitelisted tables of the test database,
   as db/init/03_readonly_user.sh does for production (D31, ADR-011).
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path

import pymysql
from pymysql.constants import CLIENT

from common.config import (
    MissingSettingError,
    load_mysql_readonly_settings,
    load_mysql_root_settings,
    load_mysql_settings,
)
from common.db import connect
from mcp_server.sql_guard import ALLOWED_TABLES

INIT_DIR = Path(__file__).resolve().parent.parent / "db" / "init"
_SAFE_DB_NAME = re.compile(r"^[A-Za-z0-9_]+$")


def schema_files(directory: Path = INIT_DIR) -> list[Path]:
    """The .sql files of `directory` in the order docker-entrypoint-initdb.d runs them (by name)."""
    return sorted(directory.glob("*.sql"), key=lambda p: p.name)


def setup_test_database(env: Mapping[str, str] | None = None) -> str:
    """Re-create the test database with the production schema. Returns its name."""
    app = load_mysql_settings(env, test=True)
    production_db = load_mysql_settings(env).database
    test_db = app.database
    if not _SAFE_DB_NAME.match(test_db):
        raise ValueError(f"MYSQL_TEST_DATABASE may only contain letters, digits and _: {test_db!r}")
    if test_db == production_db:
        raise ValueError("MYSQL_TEST_DATABASE must differ from MYSQL_DATABASE; this script drops it.")
    readonly = load_mysql_readonly_settings(env, test=True)

    scripts = [path.read_text(encoding="utf-8") for path in schema_files()]
    conn = connect(load_mysql_root_settings(env), autocommit=True, client_flag=CLIENT.MULTI_STATEMENTS)
    try:
        with conn.cursor() as cur:
            # Identifiers cannot be bound as parameters, hence the name check above.
            cur.execute(f"DROP DATABASE IF EXISTS `{test_db}`")
            cur.execute(f"CREATE DATABASE `{test_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
            cur.execute(f"GRANT ALL PRIVILEGES ON `{test_db}`.* TO %s@'%%'", (app.user,))
            cur.execute(f"USE `{test_db}`")
            for sql in scripts:
                cur.execute(sql)
                while cur.nextset():  # walk every statement so a failing one raises here
                    pass
            _grant_readonly(cur, test_db, readonly.user, readonly.password)
    finally:
        conn.close()
    return test_db


def _grant_readonly(cur, database: str, user: str, password: str) -> None:
    """The read-only account: SELECT on the whitelisted tables of `database`, nothing else.
    Re-running only resets the password and repeats the grants."""
    cur.execute("CREATE USER IF NOT EXISTS %s@'%%' IDENTIFIED BY %s", (user, password))
    cur.execute("ALTER USER %s@'%%' IDENTIFIED BY %s", (user, password))
    for table in ALLOWED_TABLES:
        cur.execute(f"GRANT SELECT ON `{database}`.`{table}` TO %s@'%%'", (user,))


def main() -> int:
    try:
        name = setup_test_database()
    except (MissingSettingError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except pymysql.err.OperationalError as exc:
        print(f"Error: cannot reach MySQL ({exc}). Is it running? Try: docker compose up -d", file=sys.stderr)
        return 1
    files = ", ".join(p.name for p in schema_files())
    print(f"Test database `{name}` is ready (schema: {files}).")
    print(f"Read-only account: SELECT on {', '.join(ALLOWED_TABLES)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
