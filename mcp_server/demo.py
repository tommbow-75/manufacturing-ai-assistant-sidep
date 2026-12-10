"""python -m mcp_server.demo: call the MCP tools through a real MCP client, without Claude Desktop.

Starts `python -m mcp_server` as a subprocess and talks to it over stdio with the same
initialize handshake Claude Desktop uses, then sends the SQL an LLM would write for a few
questions, followed by queries every layer of the defence must stop, and then the calls an
LLM would make to the other tools. Uses the settings in .env (the production database,
read-only account, API_URL).

    python -m mcp_server.demo              # every tool
    python -m mcp_server.demo query_sql    # only the calls of the named tool(s)
    python -m mcp_server.demo cross        # the cross-tool diagnosis of ticket 16, step by step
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


_WHAT_IF = {"quality_type": "M", "air_temp_k": 300.0, "process_temp_k": 310.0,
            "rotational_speed_rpm": 1300, "torque_nm": 60.0, "tool_wear_min": 200}

# The other tools: (question, tool, arguments). Their results are printed as returned.
TOOL_CASES: list[tuple[str, str, dict]] = [
    ("3 號機現在風險高嗎？", "predict_machine_risk", {"machine_id": 3}),
    ("如果扭力 60 Nm、轉速 1300 rpm、刀具磨耗 200 分鐘會怎樣？（對照：扭力 40）", "predict",
     {"readings": [_WHAT_IF, {**_WHAT_IF, "torque_nm": 40.0}]}),
    ("擋：機台編號超出 1-10", "predict_machine_risk", {"machine_id": 11}),
    ("擋：只給扭力和轉速（缺欄位）", "predict",
     {"readings": [{"quality_type": "M", "torque_nm": 60.0, "rotational_speed_rpm": 1300}]}),
    ("鑽孔斷針該怎麼處理？", "search_sop", {"question": "鑽孔斷針該怎麼處理？"}),
    ("主軸過熱要做什麼？（只看 HDF 相關的 SOP）", "search_sop",
     {"question": "主軸過熱要做什麼？", "related_failure": "HDF"}),
    ("與 SOP 無關：員工餐廳今天的午餐是什麼？", "search_sop", {"question": "員工餐廳今天的午餐是什麼？"}),
]


# Ticket 16: "3 號機良率下降，可能是什麼原因？" The calls the server instructions suggest, in
# order. The second half of the data starts at udi 5001 = 2026-10-04 11:20 (docs/schema.md 4).
SECOND_HALF = "reading_ts >= '2026-10-04 11:20:00'"
CROSS_RATES = (
    "SELECT machine_id, COUNT(*) AS readings, SUM(machine_failure) AS failures, "
    "ROUND(AVG(machine_failure) * 100, 2) AS failure_rate_pct FROM sensor_readings "
    f"WHERE {SECOND_HALF} GROUP BY machine_id ORDER BY failure_rate_pct DESC"
)
CROSS_MODES = (
    "SELECT SUM(twf) AS twf, SUM(hdf) AS hdf, SUM(pwf) AS pwf, SUM(osf) AS osf, SUM(rnf) AS rnf, "
    "ROUND(AVG(tool_wear_min), 1) AS avg_tool_wear_min, ROUND(AVG(torque_nm), 1) AS avg_torque_nm "
    f"FROM sensor_readings WHERE machine_id = 3 AND machine_failure = 1 AND {SECOND_HALF}"
)
MODE_QUESTIONS = {
    "TWF": "刀具磨耗造成故障，該怎麼處理？", "HDF": "散熱不良、溫差太小造成故障，該怎麼處理？",
    "PWF": "功率異常造成故障，該怎麼處理？", "OSF": "過負荷造成故障，該怎麼處理？",
    "RNF": "隨機故障該怎麼處理？",
}


async def run_cross(client) -> None:
    print("\n跨工具診斷：「3 號機良率下降，可能是什麼原因？」（Claude 應該做的呼叫，依序）")
    rates = await _step(client, 1, "後段各機台故障率（同一時段跨機台比較）", "query_sql", {"sql": CROSS_RATES})
    modes = await _step(client, 2, "3 號機後段故障的故障模式與讀值", "query_sql", {"sql": CROSS_MODES})
    await _step(client, 3, "3 號機目前風險", "predict_machine_risk", {"machine_id": 3})
    if modes is None or not modes.get("rows"):
        print("\n（第 2 步沒有結果，略過 SOP 檢索）")
        return
    counts = {c.upper(): v or 0 for c, v in zip(modes["columns"], modes["rows"][0]) if c in ("twf", "hdf", "pwf", "osf", "rnf")}
    top = max(counts, key=counts.get)
    print(f"\n    故障模式筆數：{counts}；最多的是 {top}")
    await _step(client, 4, f"查 {top} 相關的 SOP", "search_sop",
                {"question": MODE_QUESTIONS[top], "related_failure": top})
    if rates and rates.get("rows"):
        print(f"\n    後段故障率最高：{rates['rows'][0][0]} 號機 {rates['rows'][0][3]}%")
    print("    Claude 的回答應該包含：同時段跨機台比較的數字、主要故障模式與讀值、目前風險、"
          "引用 SOP 的處置步驟，並說明 3 號機情境是刻意設計的模擬資料。")


async def _step(client, number: int, title: str, tool: str, args: dict):
    print(f"\n[{number}] {title}")
    print(f"    {tool}({_shorten(json.dumps(args, ensure_ascii=False), 160)})")
    result = await client.call_tool(tool, args)
    text = "".join(block.text for block in result.content if block.type == "text")
    if result.is_error:
        print(f"    -> isError: {_shorten(text, 300)}")
        return None
    data = result.structured_content or {}
    if "rows" in data:
        print(f"    -> columns={data['columns']}")
        for row in data["rows"][:10]:
            print(f"       {json.dumps(row, ensure_ascii=False)}")
    else:
        print(f"    -> {_shorten(_summary(result) or text, 400)}")
    return data


def _shorten(text: str, limit: int = 150) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


async def run(only: set[str]) -> None:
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
            if "cross" in only:
                await run_cross(client)
                only = only - {"cross"}
                if not only:
                    return
            cases = CASES if not only or "query_sql" in only else []
            for number, (question, sql) in enumerate(cases, start=1):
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
            for number, (question, tool, args) in enumerate(TOOL_CASES, start=len(cases) + 1):
                if only and tool not in only:
                    continue
                print(f"\n[{number}] {question}")
                print(f"    {tool}({_shorten(json.dumps(args, ensure_ascii=False), 120)})")
                started = time.monotonic()
                result = await client.call_tool(tool, args)
                seconds = time.monotonic() - started
                text = "".join(block.text for block in result.content if block.type == "text")
                status = "isError" if result.is_error else "ok"
                print(f"    -> {status} ({seconds:.1f} s): {_shorten(_summary(result) or text, 400)}")
    print(f"\nEvery call above is one JSON line in {settings.log_dir}/<tool>.log; "
          f"the server's stderr is in {stderr_path}.")


def _summary(result) -> str | None:
    """The one-line summary of a successful tool result, when the tool gives one."""
    data = result.structured_content or {}
    if result.is_error or not data:
        return None
    if "summary" in data:
        return data["summary"]
    if "results" in data:
        if not data["found"]:
            return f"found 0 (min_score {data['min_score']}): {data['message']}"
        hits = "; ".join(f"{r['cite_as']} {r['score']:.4f}" for r in data["results"])
        warn = f" WARNING: {' '.join(data['warnings'])}" if data.get("warnings") else ""
        return f"found {data['found']} (min_score {data['min_score']}): {hits}{warn}"
    if "predictions" in data:
        probs = ", ".join(f"{p['failure_probability']:.4f}{' (>= threshold)' if p['failure_predicted'] else ''}"
                          for p in data["predictions"])
        return f"hypothetical: failure probability {probs}; threshold {data['threshold']:.4f}"
    return None


def main() -> None:
    anyio.run(run, set(sys.argv[1:]))


if __name__ == "__main__":
    main()
