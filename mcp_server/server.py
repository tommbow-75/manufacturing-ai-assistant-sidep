"""The project's single MCP server (D30): every tool is registered here, whatever the
transport (stdio now, D34; HTTP in ticket 17).

Tools: query_sql (ticket 13). predict_machine_risk / predict (ticket 14) and search_sop
(ticket 15) are added with their own register() next to query_sql.register below.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from common.config import McpSettings
from mcp_server import query_sql

INSTRUCTIONS = (
    "Tools for a PCB / electronics factory assistant built on the AI4I 2020 predictive "
    "maintenance data. Use query_sql to answer questions about sensor readings, machine "
    "failure rates, ETL runs, data quality and logged predictions. machine_id and reading_ts "
    "are simulated (say so when it matters). Answer in the user's language."
)


def create_server(settings: McpSettings) -> MCPServer:
    server = MCPServer(name="factory-assistant", instructions=INSTRUCTIONS)
    query_sql.register(server, settings)
    return server
