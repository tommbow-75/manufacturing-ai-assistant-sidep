"""python -m mcp_server.demo: call query_sql through a real MCP client, without Claude Desktop.

Starts `python -m mcp_server` as a subprocess and talks to it over stdio with the same
initialize handshake Claude Desktop uses, then sends the SQL an LLM would write for a few
questions, followed by queries every layer of the defence must stop. Uses the settings in
.env (the production database, read-only account).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

from common.config import load_mcp_settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent

CASES: list[tuple[str, str]] = [
    ("3 號機最近一週的故障率是多少？",
     "SELECT machine_id, COUNT(*) AS readings, SUM(machine_failure) AS failures, "
     "ROUND(AVG(machine_failure) * 100, 2) AS failure_rate_pct FROM sensor_readings "
     "WHERE machine_id = 3 AND reading_ts > (SELECT MAX(reading_ts) FROM sensor_readings) - INTERVAL 7 DAY "
     "GROUP BY machine_id"),
    ("上次 ETL 有幾筆被退回？",
     "SELECT run_id, status, started_at, rows_read, rows_rejected FROM etl_runs "
     "WHERE status = 'success' ORDER BY run_id DESC LIMIT 1"),
    ("品質報告：有故障但沒有故障模式的有幾筆？3 號機後段故障率？",
     "SELECT run_id, JSON_EXTRACT(quality_report, '$.warnings.failure_without_mode.count') AS failure_without_mode, "
     "JSON_EXTRACT(quality_report, '$.warnings.mode_without_failure.by_mode.rnf') AS rnf_without_failure, "
     "JSON_EXTRACT(quality_report, '$.failure_rate_by_machine.machines[2].second_half.failure_rate') AS m3_second_half "
     "FROM etl_runs WHERE status = 'success' ORDER BY run_id DESC LIMIT 1"),
    ("擋：DROP", "DROP TABLE sensor_readings"),
    ("擋：UPDATE", "UPDATE machines SET machine_name = 'hacked' WHERE machine_id = 3"),
    ("擋：多句", "SELECT COUNT(*) FROM machines; DROP TABLE machines"),
    ("擋：註解夾帶", "SELECT * FROM machines; -- DROP TABLE machines"),
    ("擋：非白名單表", "SELECT line_no, raw_line FROM etl_rejects"),
    ("擋：系統庫", "SELECT user, authentication_string FROM mysql.user"),
    ("超量：只回 200 筆並標示 truncated",
     "SELECT udi, machine_id, reading_ts, machine_failure FROM sensor_readings ORDER BY udi"),
    ("逾時：5 秒後由 MySQL 中止",
     "SELECT COUNT(*) AS n FROM sensor_readings a, sensor_readings b WHERE a.torque_nm + b.torque_nm > 1000"),
]


def _shorten(text: str, limit: int = 150) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


async def run() -> None:
    settings = load_mcp_settings()
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    stderr_path = settings.log_dir / "demo_server_stderr.log"
    # The SDK starts servers with a minimal environment unless told otherwise; pass ours so
    # variables set in the shell (they win over .env) reach the server too.
    server = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server"], cwd=str(PROJECT_ROOT),
                                   env=dict(os.environ))
    # The server's stderr (its log lines) goes to a file so it does not mix with the answers below.
    with stderr_path.open("w", encoding="utf-8") as server_stderr:
        async with Client(stdio_client(server, errlog=server_stderr), mode="legacy") as client:
            info = client.server_info
            tools = (await client.list_tools()).tools
            print(f"MCP server: {info.name if info else '?'} (stdio, protocol {client.protocol_version})")
            for tool in tools:
                print(f"  tool {tool.name}: {tool.description.splitlines()[0][:80]}... ({len(tool.description)} chars)")
            for number, (question, sql) in enumerate(CASES, start=1):
                print(f"\n[{number}] {question}")
                print(f"    SQL: {_shorten(sql)}")
                started = time.monotonic()
                result = await client.call_tool("query_sql", {"sql": sql})
                seconds = time.monotonic() - started
                if result.is_error:
                    text = "".join(block.text for block in result.content)
                    print(f"    -> isError ({seconds:.1f} s): {_shorten(text, 220)}")
                    continue
                data = result.structured_content
                rows = data["rows"]
                shown = json.dumps(rows[:3], ensure_ascii=False) + (f" ... ({len(rows)} rows)" if len(rows) > 3 else "")
                print(f"    -> ok ({seconds:.1f} s) columns={data['columns']}")
                print(f"       rows={shown} row_count={data['row_count']} truncated={data['truncated']}")
    log_file = settings.log_dir / "query_sql.log"
    print(f"\nEvery call above is one JSON line in {log_file}; the server's stderr is in {stderr_path}.")


def main() -> None:
    anyio.run(run)


if __name__ == "__main__":
    main()
