# 14: MCP search_sop 工具

**Branch:** feat/v0.3.5-mcp-search-sop
**Blocked by:** 11 檢索評估與 embedding 選定、12 MCP server 與 query_sql
**Blocks:** 15 MVP 交付：跨工具問答與 README、16 MCP HTTP 傳輸與存取控制、17 自寫 LLM client（工具呼叫循環）
**Status:** todo
**學習目標:** RAG 的最後一哩：門檻、過濾與引用出處如何降低幻覺。

**What to build:** 在 Claude Desktop 問「鑽孔斷針該怎麼處理？」，Claude 呼叫 `search_sop`，取得前 5 段文字與 `doc_id`、章節路徑、相似度分數，回答時引用出處。問題跟 SOP 無關時，工具回傳「找不到足夠相關的段落」，而不是硬湊答案。

- [ ] 只回傳前 5 段；可選用 `related_failure`、`process` 過濾；最低門檻採 11 號票的校正值（D33）
- [ ] 工具說明要求回答時引用 `doc_id` 與章節
- [ ] 測試使用 Qdrant 記憶體模式：低於門檻回空結果、過濾條件生效
- [ ] Qdrant 或 Ollama 沒啟動時回傳可讀的錯誤
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
