# 13: MCP 預測工具

**Branch:** feat/v0.3.4-mcp-predict-tools
**Blocked by:** 06 預測 API 與容器化、12 MCP server 與 query_sql
**Blocks:** 15 MVP 交付：跨工具問答與 README
**Status:** todo
**學習目標:** 工具介面設計：同一個後端依使用情境拆成兩個工具，讓 LLM 更容易選對。

**What to build:** 在 Claude Desktop 問「3 號機現在風險高嗎？」，Claude 呼叫 `predict_machine_risk(machine_id, last_n)`：工具撈出該機台最近 n 筆讀值、送進 `/predict`，回傳風險摘要。問「如果扭力 60 Nm、轉速 1300 rpm 會怎樣？」，Claude 呼叫 `predict(readings)` 做假設分析。API 沒啟動時回傳可讀的錯誤。

- [ ] 兩個工具都透過 `/predict`，MCP server 內不載入模型（D32）
- [ ] 參數驗證：機台編號 1–10、`last_n` 設上限、感測值缺欄位時說明缺哪個
- [ ] 撈資料使用 12 號票建立的唯讀帳號
- [ ] 測試以假 API 驗證工具行為，含 API 斷線情境
- [ ] 工具說明文字讓 LLM 分得清「查現況」與「假設分析」
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
