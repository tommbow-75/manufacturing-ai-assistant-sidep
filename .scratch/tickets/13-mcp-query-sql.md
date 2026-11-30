# 13: MCP server 與 query_sql

**Branch:** feat/v0.3.3-mcp-query-sql
**Blocked by:** 04 ETL 資料品質報告、08 預測紀錄與漂移偵測
**Status:** done
**學習目標:** 縱深防禦：讓 LLM 自己寫 SQL 時，真正的安全保證來自哪一層。

**What to build:** 擁有者在 Claude Desktop 設定好 MCP server（透過 `wsl` 指令以 stdio 啟動）後，用中文問「3 號機最近一週的故障率是多少？」或「上次 ETL 有幾筆被退回？」，Claude 會自己寫 SELECT、呼叫 `query_sql` 並根據結果回答。寫入語句、多句 SQL、非白名單資料表、超時查詢都會被擋下，並回傳 LLM 看得懂的錯誤訊息。這張票同時建立 MCP server 本體，後續工具都掛在同一份 server 上。

- [ ] 確認 Claude Desktop 已安裝，且可以使用本機 MCP server（未討論的假設 1）（待擁有者：在 Windows 安裝 Claude Desktop，依 README 第 12 步設定 `claude_desktop_config.json`，確認工具選單出現 `factory-assistant`／`query_sql`，並問「3 號機最近一週的故障率是多少？」得到 980 筆、47 筆故障、約 4.80%；雲端無法驗證 Claude Desktop 與免費方案是否可用本機 MCP server）
- [x] 唯讀帳號只對 `sensor_readings`、`machines`、`etl_runs`、`prediction_logs` 有 SELECT 權限，由資料庫初始化建立，密碼只放環境變數（D31、ADR-011）
- [x] 用 `sqlglot` 檢查只有一句 SELECT；強制最多 200 筆並標示是否被截斷；5 秒逾時；每次呼叫完整寫入日誌
- [x] 工具說明附資料表說明（欄位意義、模擬欄位標註、品質報告欄位）
- [x] 安全測試：DROP／UPDATE、多句、註解夾帶、非白名單表、超量、超時都被擋；並證明即使繞過 `sqlglot`，唯讀帳號也無法寫入
- [x] README：Claude Desktop 設定步驟，註明 Windows 端與 WSL 端的差異（D34）
- [x] 面試筆記：含 A 方案（白名單範本）的取捨，以及 3 個追問
