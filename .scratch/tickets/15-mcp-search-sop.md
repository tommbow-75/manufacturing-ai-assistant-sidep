# 15: MCP search_sop 工具

**Branch:** feat/v0.3.5-mcp-search-sop
**Blocked by:** 12 檢索評估與 embedding 選定、13 MCP server 與 query_sql
**Status:** done
**學習目標:** RAG 的「不知道就說不知道」：用相似度門檻防止 LLM 硬湊答案。

**What to build:** 在 Claude Desktop 問「鑽孔斷針該怎麼處理？」，Claude 呼叫 `search_sop`，取得前 5 段文字與 `doc_id`、章節路徑、相似度分數，回答時引用出處。問題跟 SOP 無關時，工具回傳「找不到足夠相關的段落」，而不是硬湊答案。

- [x] 只回傳前 5 段；可選用 `related_failure`、`process` 過濾；最低門檻採 12 號票的校正值（D33）（程式讀 `.env` 的 `SOP_MIN_SCORE`；2026-12-08 擁有者填入 0.60，`granite-embedding:278m`，無關問題「員工餐廳午餐」回 `found 0`）
- [x] 工具說明要求回答時引用 `doc_id` 與章節
- [x] 測試使用 Qdrant 記憶體模式：低於門檻回空結果、過濾條件生效
- [x] Qdrant 或 Ollama 沒啟動時回傳可讀的錯誤
- [x] 面試筆記補上本模組的設計取捨與 3 個追問
- [x] Claude Desktop 驗收（2026-12-08 擁有者回報：`search_sop` 在 Claude Desktop 測試通過）
