"""Open MySQL connections from MySQLSettings."""

from __future__ import annotations

from typing import Any

import pymysql
from pymysql.connections import Connection

from common.config import MySQLSettings


def connect(settings: MySQLSettings, *, autocommit: bool = False, connect_timeout: int = 5, **kwargs: Any) -> Connection:
    """Return a new PyMySQL connection. The caller is responsible for closing it."""
    return pymysql.connect(
        host=settings.host,
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
        charset="utf8mb4",
        autocommit=autocommit,
        connect_timeout=connect_timeout,
        **kwargs,
    )
