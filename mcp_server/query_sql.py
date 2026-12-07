"""The query_sql tool (D31, ADR-011): the LLM writes a SELECT, the server checks it, runs it
with the read-only account and answers with the rows or a reason it can act on.

Layers, outermost first (each one is in its own module):
1. sql_guard.check_sql: one SELECT, whitelisted tables, no comments/variables/SLEEP, row cap.
2. sql_runner.run_select: read-only account (the real guarantee), 5 s server-side limit.
3. call_log.CallLog: every call, accepted or not, in logs/query_sql.log.
"""

from __future__ import annotations

import json
import time
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations

from common.config import McpSettings
from mcp_server.call_log import CallLog
from mcp_server.schema_doc import query_sql_description
from mcp_server.sql_guard import ALLOWED_TABLES, check_sql
from mcp_server.sql_runner import QueryFailedError, QueryTimeoutError, run_select

ROW_LIMIT = 200
TIMEOUT_S = 5


def register(server: MCPServer, settings: McpSettings) -> None:
    log = CallLog(settings.log_dir, "query_sql")

    def query_sql(sql: str) -> CallToolResult:
        return answer(sql, settings, log)

    server.add_tool(
        query_sql,
        name="query_sql",
        title="Query the factory database (read-only SQL)",
        description=query_sql_description(tables=ALLOWED_TABLES, row_limit=ROW_LIMIT, timeout_s=TIMEOUT_S),
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    )


def answer(sql: str, settings: McpSettings, log: CallLog) -> CallToolResult:
    """Check, run and log one call. Never raises: every failure is an error result."""
    started = time.monotonic()

    def done(status: str, *, text: str, data: dict[str, Any] | None = None, **fields: Any) -> CallToolResult:
        log.write(sql=sql, status=status, elapsed_ms=round((time.monotonic() - started) * 1000), **{
            "reason": None, "executed_sql": None, "row_count": None, "truncated": None, "error": None, **fields,
        })
        if data is None:
            return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=data)

    if settings.readonly_db is None:
        return done("error", text=f"The database is not configured for this tool: {settings.unavailable_reason}",
                    error=settings.unavailable_reason)

    check = check_sql(sql, row_limit=ROW_LIMIT)
    if not check.allowed:
        return done("rejected", text=f"Rejected by the SQL check: {check.reason}", reason=check.reason)

    try:
        result = run_select(settings.readonly_db, check.sql, timeout_s=TIMEOUT_S, row_limit=ROW_LIMIT)
    except QueryTimeoutError as exc:
        return done("timeout", text=f"{exc} Make the query cheaper: filter on machine_id or reading_ts, "
                                    "aggregate, avoid joins without a condition.",
                    executed_sql=check.sql, error=str(exc))
    except QueryFailedError as exc:
        return done("error", text=f"MySQL refused the query: {exc}", executed_sql=check.sql, error=str(exc))

    data: dict[str, Any] = {
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "row_limit": ROW_LIMIT,
    }
    if result.truncated:
        data["note"] = (f"More rows matched; only the first {ROW_LIMIT} are shown. "
                        "Aggregate (COUNT, AVG, GROUP BY) or filter to see everything.")
    return done("ok", text=json.dumps(data, ensure_ascii=False), data=data, executed_sql=check.sql,
                row_count=result.row_count, truncated=result.truncated)
