# 17: 自寫 LLM client（工具呼叫循環）

**Branch:** feat/v0.4.1-llm-client-tool-loop
**Blocked by:** 14 MCP search_sop 工具
**Blocks:** 18 對話紀錄與成效追蹤（MongoDB）、20 n8n 每日異常摘要
**Status:** todo
**學習目標:** Agent 的本質：工具呼叫循環（模型要求工具 → 執行 → 回填結果 → 直到產出答案），以及用薄介面隔離 LLM 供應商。

**What to build:** 擁有者用自寫的 client 以中文提問：client 連上 MCP server、把 4 個工具交給 LLM，自己跑工具呼叫循環直到產出答案，多輪對話會保留上下文。第一個供應商是 Claude Sonnet 5.5；在環境變數切換供應商時，client 的其他部分不用改。不使用 LangChain 等大型框架。

- [ ] 📍 D40／D24 檢查點：開工前跟擁有者確認使用 Claude API（費用）或改用 Qwen＋bge-m3，結論記入決策樹
- [ ] 開工前走訪待決分支「client 的對話記憶與上下文管理」
- [ ] 薄介面：供應商實作只負責「訊息＋工具定義 → 模型回應」，循環邏輯與供應商無關
- [ ] 循環設最大回合數；工具錯誤回填給模型，不中斷對話
- [ ] 測試：用假供應商重播固定回應驗證循環；實際呼叫 Claude 的測試在 CI 自動略過（D41）
- [ ] API key 只放環境變數，環境變數範本同步更新
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
