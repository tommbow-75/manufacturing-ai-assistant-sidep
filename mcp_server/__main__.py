"""python -m mcp_server: the MCP server over stdio (D34), as Claude Desktop starts it.

stdout carries the MCP protocol only. Logs go to stderr (Claude Desktop keeps it in its
MCP log files) and to logs/<tool>.log.
"""

from __future__ import annotations

import logging
import sys

from common.config import load_mcp_settings
from mcp_server.server import create_server


def main() -> None:
    # Configured before the SDK's own basicConfig call, which then leaves it alone.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_mcp_settings()
    log = logging.getLogger("mcp_server")
    if settings.readonly_db is None:
        log.warning("query_sql has no database: %s", settings.unavailable_reason)
    else:
        db = settings.readonly_db
        log.info("query_sql uses %s@%s:%s/%s; call log in %s", db.user, db.host, db.port, db.database, settings.log_dir)
    log.info("predict_machine_risk / predict call the prediction API at %s", settings.api_url)
    create_server(settings).run("stdio")


if __name__ == "__main__":
    main()
