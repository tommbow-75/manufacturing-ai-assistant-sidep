---
status : Accepted
---

## Context
MCP 工具 `query_sql` 讓 LLM 查詢 MySQL。可選的做法有：只提供白名單的 SQL 範本、讓 LLM 自己寫 SQL 再加上多層防線、兩者都提供。範本最安全，但彈性低，展示不出 LLM 的能力；讓 LLM 自由寫 SQL，則有注入、資料外洩和拖垮資料庫的風險。任何單一層的應用程式檢查都可能被繞過。

## Decision
讓 LLM 自己寫 SQL，並採用縱深防禦：唯讀帳號加資料表白名單（`sensor_readings`、`machines`、`etl_runs`、`prediction_logs`）、用 `sqlglot` 確認只有一句 SELECT、強制最多 200 筆、5 秒逾時、完整日誌，並提供資料表說明（D31）。

## Consequences
- 正面：真正的保證來自資料庫權限，應用層的檢查只是額外防線；LLM 可以回答範本沒想到的問題。
- 負面：要多建一個資料庫帳號並管理權限；LLM 可能寫出錯誤或低效率的 SQL，需要靠資料表說明和逾時來兜底；結果被截斷可能讓 LLM 誤判，要在回傳中標示。
