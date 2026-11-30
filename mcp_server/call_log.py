"""Per-tool call log of the MCP server: one JSON line per call, in <log_dir>/<tool>.log,
plus a one-line summary on stderr.

Never stdout: under stdio, stdout is the MCP protocol channel, and any stray text there
breaks the client's message stream (tests/integration/test_mcp_stdio.py checks it).
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("mcp_server")


class CallLog:
    def __init__(self, log_dir: Path, tool: str):
        self.tool = tool
        self.path = Path(log_dir) / f"{tool}.log"
        self._lock = threading.Lock()  # sync tools run in worker threads

    def write(self, **fields: Any) -> dict[str, Any]:
        """Append one record (time and tool name added here) and return it."""
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "tool": self.tool, **fields}
        line = json.dumps(record, ensure_ascii=False, default=str)
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
        except OSError as exc:  # a full disk must not take the tool down
            logger.warning("%s: call log not written to %s (%s)", self.tool, self.path, exc)
        logger.info("%s %s", self.tool, line)
        return record
