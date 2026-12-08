"""The project's single MCP server (D30): every tool is registered here, whatever the
transport (stdio now, D34; HTTP in ticket 17).

Tools (4, D32): query_sql (ticket 13), predict_machine_risk and predict (ticket 14),
search_sop (ticket 15).
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from common.config import McpSettings
from mcp_server import predict_tools, query_sql

INSTRUCTIONS = (
    "Tools for a PCB / electronics factory assistant built on the AI4I 2020 predictive "
    "maintenance data. Use query_sql to answer questions about sensor readings, machine "
    "failure rates, ETL runs, data quality and logged predictions. Use predict_machine_risk "
    "for a machine's current failure risk and predict for what-if questions about sensor "
    "values (say that the result is hypothetical). machine_id and reading_ts are simulated "
    "(say so when it matters). Answer in the user's language."
)


def create_server(settings: McpSettings, *, predict_options: dict[str, Any] | None = None) -> MCPServer:
    """The server with every tool. predict_options (fetch_readings, transport) replace the
    database and the prediction API in tests."""
    server = MCPServer(name="factory-assistant", instructions=INSTRUCTIONS)
    query_sql.register(server, settings)
    predict_tools.register(server, settings, **(predict_options or {}))
    return server
