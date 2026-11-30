"""`python -m mcp_server` over stdio, the way Claude Desktop starts it (D34).

Talks raw JSON-RPC to a real subprocess, with the initialize handshake Claude Desktop uses,
and checks that stdout carries protocol messages only: every line is a JSON-RPC message,
while the server's own logs go to stderr and to logs/query_sql.log.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from common.config import load_mysql_readonly_settings

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_stdio_server_answers_a_tool_call_and_keeps_stdout_for_the_protocol(tmp_path):
    env = {
        **os.environ,
        "MYSQL_DATABASE": load_mysql_readonly_settings(test=True).database,  # read the test database
        "MCP_LOG_DIR": str(tmp_path),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_server"], cwd=PROJECT_ROOT, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
    )
    watchdog = threading.Timer(60, proc.kill)
    watchdog.start()
    stdout_lines: list[str] = []

    def send(message: dict) -> None:
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def response_to(request_id: int) -> dict:
        while True:
            line = proc.stdout.readline()
            assert line, "server closed stdout before answering"
            stdout_lines.append(line)
            message = json.loads(line)
            if message.get("id") == request_id:
                return message

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0"}}})
        init = response_to(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "query_sql", "arguments": {"sql": "SELECT COUNT(*) AS machines FROM machines"}}})
        called = response_to(2)
        proc.stdin.close()
        stdout_rest, stderr = proc.stdout.read(), proc.stderr.read()
        proc.wait(timeout=30)
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
    stdout_lines.extend(stdout_rest.splitlines(keepends=True))

    assert init["result"]["serverInfo"]["name"] == "factory-assistant"
    assert called["result"]["isError"] is False
    assert called["result"]["structuredContent"]["rows"] == [[10]]
    # stdout: nothing but JSON-RPC messages
    assert all(json.loads(line)["jsonrpc"] == "2.0" for line in stdout_lines if line.strip())
    # the logs went elsewhere
    assert "query_sql" in stderr and "SELECT COUNT(*) AS machines FROM machines" in stderr
    record = json.loads((tmp_path / "query_sql.log").read_text(encoding="utf-8").splitlines()[-1])
    assert (record["status"], record["row_count"]) == ("ok", 1)
