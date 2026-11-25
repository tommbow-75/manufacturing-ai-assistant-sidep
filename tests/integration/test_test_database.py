import pytest

from common.config import load_mysql_settings

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {"machines", "sensor_readings", "etl_runs", "etl_rejects", "prediction_logs"}


def test_connected_to_the_test_database(mysql_test_conn):
    with mysql_test_conn.cursor() as cur:
        cur.execute("SELECT DATABASE()")
        (current,) = cur.fetchone()
    assert current == load_mysql_settings(test=True).database


def test_schema_tables_exist(mysql_test_conn):
    with mysql_test_conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        tables = {name for (name,) in cur.fetchall()}
    assert tables == EXPECTED_TABLES


def test_machines_are_seeded(mysql_test_conn):
    with mysql_test_conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM machines")
        (count,) = cur.fetchone()
    assert count == 10
