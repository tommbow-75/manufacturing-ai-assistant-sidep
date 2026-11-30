"""Application-side check of the SQL that query_sql receives (D31, ADR-011).

check_sql(sql) parses the text with sqlglot (MySQL dialect) and either returns the SQL to
run, re-generated from the parse tree with the row cap applied, or a reason written for
the LLM: what was wrong and what to send instead.

This is the outer layer of the defence, not the guarantee. The query runs with a
read-only account that can only SELECT from the four whitelisted tables, so anything this
module misses is still refused by MySQL itself (tests/integration/test_sql_runner.py).
What the guard adds: clear messages instead of raw MySQL errors, no statements the
account could still run (SLEEP, locking reads, variables), and the row cap.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.optimizer.scope import traverse_scope

DIALECT = "mysql"
DEFAULT_ROW_LIMIT = 200

# The only tables the read-only account may read (D31). etl_rejects is left out on
# purpose: raw_line is the source file's text, verbatim. The same list is granted by
# db/init/03_readonly_user.sh and scripts/setup_test_db.py.
ALLOWED_TABLES: tuple[str, ...] = ("sensor_readings", "machines", "etl_runs", "prediction_logs")

# Functions that can stall the server, hold locks, wait on replication or read files.
# Most need no extra privilege, so the database account alone would not stop them.
BLOCKED_FUNCTIONS = frozenset({
    "SLEEP", "BENCHMARK",
    "GET_LOCK", "RELEASE_LOCK", "RELEASE_ALL_LOCKS", "IS_FREE_LOCK", "IS_USED_LOCK",
    "LOAD_FILE",
    "SOURCE_POS_WAIT", "MASTER_POS_WAIT", "WAIT_FOR_EXECUTED_GTID_SET",
    "WAIT_UNTIL_SQL_THREAD_AFTER_GTIDS",
})

# sqlglot logs a warning when it falls back to an opaque Command (CALL, GRANT, ...);
# the guard rejects those anyway, so the warning is only noise on stderr.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


@dataclass(frozen=True)
class SqlCheck:
    """allowed: `sql` is what to run. Rejected: `reason` says why, `sql` is None."""

    allowed: bool
    sql: str | None = None
    reason: str | None = None
    tables: tuple[str, ...] = ()  # whitelisted tables the query reads, in order of appearance


class _Rejected(Exception):
    pass


def check_sql(
    sql: str,
    *,
    allowed_tables: tuple[str, ...] = ALLOWED_TABLES,
    row_limit: int = DEFAULT_ROW_LIMIT,
) -> SqlCheck:
    """Allow exactly one read-only SELECT over `allowed_tables`, capped at row_limit + 1 rows.

    The extra row lets the runner tell "exactly row_limit rows" from "more than that"
    (truncated). A LIMIT the query already has is kept when it is smaller.
    """
    try:
        tree = _parse_single_select(sql)
        _reject_unsafe_parts(tree)
        tables = _check_tables(tree, allowed_tables)
        _apply_row_cap(tree, row_limit + 1)
    except _Rejected as exc:
        return SqlCheck(allowed=False, reason=str(exc))
    return SqlCheck(allowed=True, sql=tree.sql(dialect=DIALECT), tables=tables)


def _parse_single_select(sql: str) -> exp.Expression:
    if not sql.strip().strip(";").strip():
        raise _Rejected("Empty SQL. Send one SELECT statement.")
    try:
        tokens = sqlglot.tokenize(sql, read=DIALECT)
    except TokenError as exc:
        raise _Rejected(f"Could not parse the SQL as MySQL: {exc}") from None
    if any(token.comments for token in tokens):
        raise _Rejected(
            "Comments and optimizer hints (--, #, /* */, /*+ */) are not allowed. "
            "Send the SELECT statement alone, without comments."
        )
    try:
        statements = [s for s in sqlglot.parse(sql, read=DIALECT) if s is not None]
    except ParseError as exc:
        raise _Rejected(
            f"Could not parse the SQL as MySQL: {_first_line(exc)}. Only a single SELECT is accepted."
        ) from None
    if len(statements) != 1:
        raise _Rejected(
            f"Only one statement is allowed; found {len(statements)}. "
            "Send a single SELECT without ';' between statements."
        )
    tree = statements[0]
    while isinstance(tree, exp.Subquery) and not tree.alias:  # "(SELECT ...)" alone
        tree = tree.this
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise _Rejected(
            f"Only SELECT queries are allowed (this statement is {_statement_keyword(tree)}). "
            "This tool is read-only."
        )
    return tree


def _reject_unsafe_parts(tree: exp.Expression) -> None:
    for node in tree.walk():
        if isinstance(node, exp.Into):
            raise _Rejected("SELECT ... INTO (files or variables) is not allowed. Return the rows instead.")
        if isinstance(node, exp.Lock):
            raise _Rejected("Locking reads (FOR UPDATE, FOR SHARE, LOCK IN SHARE MODE) are not allowed.")
        if isinstance(node, (exp.Parameter, exp.SessionParameter)):
            raise _Rejected("User and system variables (@name, @@name) are not allowed.")
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command)):
            raise _Rejected(
                f"Only SELECT queries are allowed; found a {_statement_keyword(node)} inside the query."
            )
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).upper()
            if name in BLOCKED_FUNCTIONS:
                raise _Rejected(f"Function {name}() is not allowed: it can stall the server or reach outside the tables.")


def _check_tables(tree: exp.Expression, allowed: tuple[str, ...]) -> tuple[str, ...]:
    """Whitelisted tables the query reads. Tables are found per scope, so a CTE that reuses
    a table's name inside its own definition still counts as reading that table."""
    allowed_lower = {name.lower(): name for name in allowed}
    real_tables: list[exp.Table] = []
    for scope in traverse_scope(tree):
        real_tables.extend(src for src in scope.sources.values() if isinstance(src, exp.Table))
    real_ids = {id(t) for t in real_tables}
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}

    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # A table function. MySQL has one, JSON_TABLE; it only reads its arguments.
            if isinstance(table.this, exp.JSONTable):
                continue
            raise _Rejected(f"Table function {table.this.sql(dialect=DIALECT)} is not allowed.")
        if table.args.get("db") or table.args.get("catalog"):
            raise _Rejected(
                f"Table names with a database prefix ({table.sql(dialect=DIALECT)}) are not allowed; "
                "system schemas such as information_schema and mysql are off limits. "
                f"Use the table name alone: {', '.join(allowed)}."
            )
        if id(table) not in real_ids and table.name.lower() in cte_names:
            continue  # a reference to a CTE of this query
        if table.name.lower() not in allowed_lower:
            raise _Rejected(f"Table `{table.name}` is not available. Allowed tables: {', '.join(allowed)}.")

    seen: list[str] = []
    for table in real_tables:
        name = allowed_lower.get(table.name.lower())
        if name and name not in seen:
            seen.append(name)
    return tuple(seen)


def _apply_row_cap(tree: exp.Expression, cap: int) -> None:
    limit = tree.args.get("limit")
    if limit is not None:
        value = limit.expression
        if not (isinstance(value, exp.Literal) and value.is_int):
            raise _Rejected("LIMIT must be a plain number.")
        if int(value.this) <= cap:
            return
    tree.set("limit", exp.Limit(expression=exp.Literal.number(cap)))


def _statement_keyword(node: exp.Expression) -> str:
    if isinstance(node, exp.Command):
        return str(node.this).upper()
    return node.key.upper()


def _first_line(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    if errors:
        return str(errors[0].get("description", exc))
    return str(exc).splitlines()[0]
