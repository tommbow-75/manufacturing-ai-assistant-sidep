"""Spec for the read-only account of query_sql (D31, ADR-011), as scripts.setup_test_db
creates it for the test database: SELECT on the four whitelisted tables, nothing else.

The same grants are created for production by db/init/03_readonly_user.sh
(tests/unit/test_readonly_user_script.py keeps its table list in step).
"""

import re

import pytest

from common.config import load_mysql_readonly_settings
from common.db import connect

pytestmark = pytest.mark.integration


@pytest.fixture
def readonly_conn():
    conn = connect(load_mysql_readonly_settings(test=True), autocommit=True)
    yield conn
    conn.close()


def test_the_account_holds_select_on_exactly_the_four_whitelisted_tables(readonly_conn):
    test_db = load_mysql_readonly_settings(test=True).database
    with readonly_conn.cursor() as cur:
        cur.execute("SHOW GRANTS")
        grants = [line for (line,) in cur.fetchall()]

    on_test_db = sorted(g for g in grants if f"`{test_db}`." in g)
    tables = [re.search(rf"ON `{test_db}`\.`(\w+)`", g).group(1) for g in on_test_db]
    assert sorted(tables) == ["etl_runs", "machines", "prediction_logs", "sensor_readings"]
    assert all(g.startswith("GRANT SELECT ON") for g in on_test_db)
    # Server-wide it has nothing but the right to log in.
    assert [g for g in grants if " ON *.* " in g] == [g for g in grants if g.startswith("GRANT USAGE ON *.*")]


def test_the_account_sees_only_the_whitelisted_tables(readonly_conn):
    with readonly_conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        tables = {name for (name,) in cur.fetchall()}
    assert tables == {"sensor_readings", "machines", "etl_runs", "prediction_logs"}
