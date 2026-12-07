"""Spec for the SQL guard of query_sql (D31, ADR-011): one SQL string in, either the SQL
to run (normalised by sqlglot, with the row cap applied) or a reason the LLM can act on.

The guard is the application-side layer only. The real guarantee is the read-only
database account (tests/integration/test_sql_runner.py proves the database refuses the
same statements on its own).
"""

import pytest

from mcp_server.sql_guard import ALLOWED_TABLES, check_sql


def rejected(sql: str) -> str:
    """Check `sql`, assert it is rejected, return the reason (lower case)."""
    result = check_sql(sql)
    assert not result.allowed, f"expected a rejection, got: {result.sql}"
    assert result.sql is None
    return result.reason.lower()


# --- what passes, and how it is rewritten -------------------------------------------------


def test_whitelist_is_the_four_tables_of_d31():
    assert ALLOWED_TABLES == ("sensor_readings", "machines", "etl_runs", "prediction_logs")


def test_simple_select_passes_with_the_row_cap_plus_one():
    result = check_sql("select machine_id, machine_name from machines")

    assert result.allowed
    assert result.reason is None
    # 201, not 200: one extra row tells the runner the result was cut (truncated).
    assert result.sql == "SELECT machine_id, machine_name FROM machines LIMIT 201"
    assert result.tables == ("machines",)


def test_trailing_semicolon_is_accepted():
    assert check_sql("SELECT udi FROM sensor_readings;").sql == "SELECT udi FROM sensor_readings LIMIT 201"


def test_a_smaller_limit_of_the_query_is_kept():
    assert check_sql("SELECT udi FROM sensor_readings LIMIT 5").sql == "SELECT udi FROM sensor_readings LIMIT 5"


def test_a_larger_limit_is_lowered_to_the_cap_plus_one_and_the_offset_is_kept():
    result = check_sql("SELECT udi FROM sensor_readings ORDER BY udi LIMIT 10, 500")

    assert result.sql == "SELECT udi FROM sensor_readings ORDER BY udi LIMIT 201 OFFSET 10"


def test_the_cap_is_a_parameter():
    assert check_sql("SELECT udi FROM sensor_readings", row_limit=3).sql == "SELECT udi FROM sensor_readings LIMIT 4"


def test_union_gets_one_limit_on_the_whole_result():
    result = check_sql("SELECT machine_id FROM machines UNION SELECT machine_id FROM sensor_readings")

    assert result.sql == "SELECT machine_id FROM machines UNION SELECT machine_id FROM sensor_readings LIMIT 201"
    assert result.tables == ("machines", "sensor_readings")


def test_aggregate_with_subquery_and_json_extract_passes():
    sql = (
        "SELECT run_id, JSON_EXTRACT(quality_report, '$.warnings.failure_without_mode.count') AS fwm "
        "FROM etl_runs WHERE run_id = (SELECT MAX(run_id) FROM etl_runs WHERE status = 'success')"
    )
    result = check_sql(sql)

    assert result.allowed
    assert result.tables == ("etl_runs",)


def test_with_select_passes_and_cte_names_are_not_tables():
    sql = (
        "WITH last_week AS (SELECT * FROM sensor_readings "
        "WHERE reading_ts > (SELECT MAX(reading_ts) FROM sensor_readings) - INTERVAL 7 DAY) "
        "SELECT machine_id, AVG(machine_failure) AS rate FROM last_week GROUP BY machine_id"
    )
    result = check_sql(sql)

    assert result.allowed
    assert result.tables == ("sensor_readings",)


def test_json_table_over_a_whitelisted_column_passes():
    sql = (
        "SELECT m.machine_id, m.rate FROM etl_runs, JSON_TABLE(quality_report, "
        "'$.failure_rate_by_machine.machines[*]' COLUMNS (machine_id INT PATH '$.machine_id', "
        "rate DOUBLE PATH '$.all.failure_rate')) AS m WHERE run_id = 1"
    )
    assert check_sql(sql).allowed


def test_table_names_are_compared_without_case():
    assert check_sql("SELECT * FROM MACHINES").allowed


def test_comment_characters_inside_string_literals_are_data_not_comments():
    assert check_sql("SELECT udi FROM sensor_readings WHERE product_id = 'M--1#2/*3*/'").allowed


# --- what is rejected -----------------------------------------------------------------------


@pytest.mark.parametrize("sql", ["", "   ", ";"])
def test_empty_sql_is_rejected(sql):
    assert "empty" in rejected(sql)


@pytest.mark.parametrize(
    ("sql", "keyword"),
    [
        ("DROP TABLE sensor_readings", "drop"),
        ("UPDATE machines SET machine_name = 'x' WHERE machine_id = 3", "update"),
        ("DELETE FROM sensor_readings", "delete"),
        ("INSERT INTO machines VALUES (11, 'Machine 11', 1)", "insert"),
        ("ALTER TABLE machines ADD COLUMN x INT", "alter"),
        ("CREATE TABLE x (a INT)", "create"),
        ("TRUNCATE TABLE sensor_readings", "truncate"),
        ("GRANT ALL ON *.* TO someone", "grant"),
        ("SET @a = 1", "set"),
        ("CALL some_procedure()", "call"),
        ("SHOW TABLES", "show"),
    ],
)
def test_anything_but_select_is_rejected_and_named(sql, keyword):
    reason = rejected(sql)

    assert "only select" in reason
    assert keyword in reason


@pytest.mark.parametrize(
    "sql",
    [
        "LOAD DATA INFILE '/tmp/x.csv' INTO TABLE machines",
        "SELECT * FROM machines INTO OUTFILE '/tmp/machines.csv'",
    ],
)
def test_file_statements_sqlglot_cannot_parse_are_rejected(sql):
    assert "could not parse" in rejected(sql)


def test_select_into_a_variable_is_rejected():
    assert "into" in rejected("SELECT machine_name INTO @name FROM machines WHERE machine_id = 3")


def test_two_statements_are_rejected():
    reason = rejected("SELECT 1; DROP TABLE machines")

    assert "one statement" in reason
    assert "found 2" in reason


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; -- DROP TABLE machines",
        "SELECT * FROM machines -- WHERE machine_id = 3",
        "SELECT * FROM machines # trailing hash comment",
        "SELECT /* hidden */ * FROM machines",
        "SELECT /*+ MAX_EXECUTION_TIME(600000) */ * FROM machines",
        # MySQL *executes* /*! ... */; sqlglot sees a comment. Rejected, never run.
        "SELECT machine_id /*!50000 , (SELECT COUNT(*) FROM etl_rejects) AS hidden */ FROM machines",
    ],
)
def test_comments_and_optimizer_hints_are_rejected(sql):
    assert "comment" in rejected(sql)


def test_a_table_outside_the_whitelist_is_rejected_with_the_allowed_list():
    reason = rejected("SELECT raw_line FROM etl_rejects")

    assert "etl_rejects" in reason
    assert "sensor_readings, machines, etl_runs, prediction_logs" in reason


def test_a_non_whitelisted_table_hidden_in_a_subquery_is_rejected():
    assert "etl_rejects" in rejected("SELECT udi FROM sensor_readings WHERE udi IN (SELECT line_no FROM etl_rejects)")


def test_a_cte_cannot_shadow_a_table_it_reads():
    # In MySQL, `etl_rejects` inside its own (non-recursive) definition is the real table.
    assert "etl_rejects" in rejected("WITH etl_rejects AS (SELECT * FROM etl_rejects) SELECT * FROM etl_rejects")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM information_schema.tables",
        "SELECT user, authentication_string FROM mysql.user",
        "SELECT * FROM performance_schema.threads",
        "SELECT * FROM factory.machines",
    ],
)
def test_database_qualified_tables_are_rejected(sql):
    assert "database prefix" in rejected(sql)


@pytest.mark.parametrize("function", ["SLEEP(10)", "BENCHMARK(100000000, MD5('x'))", "GET_LOCK('etl', 10)", "LOAD_FILE('/etc/passwd')"])
def test_functions_that_stall_or_reach_outside_are_rejected(function):
    reason = rejected(f"SELECT {function} FROM machines")

    assert function.split("(")[0].lower() in reason


@pytest.mark.parametrize("sql", ["SELECT @@datadir", "SELECT @x FROM machines"])
def test_variables_are_rejected(sql):
    assert "variable" in rejected(sql)


@pytest.mark.parametrize("sql", ["SELECT * FROM machines FOR UPDATE", "SELECT * FROM machines LOCK IN SHARE MODE"])
def test_locking_reads_are_rejected(sql):
    assert "lock" in rejected(sql)


def test_unparseable_sql_is_rejected_with_the_parser_message():
    assert "could not parse" in rejected("SELEC machine_id FROM machines")
