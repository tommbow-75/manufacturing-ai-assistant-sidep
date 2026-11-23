# 18: 自寫 LLM client（工具呼叫循環）

**Branch:** feat/v0.4.1-llm-client-tool-loop
**Blocked by:** 16 MVP 交付：跨工具問答與 README
**Status:** todo
**學習目標:** Agent 的本質：不靠框架，自己寫出工具呼叫循環與供應商薄介面。

**What to build:** 擁有者用自寫的 client 以中文提問：client 連上 MCP server、把 4 個工具交給 LLM，自己跑工具呼叫循環直到產出答案，多輪對話會保留上下文。第一個供應商是 Claude Sonnet 5.5；在環境變數切換供應商時，client 的其他部分不用改。不使用 LangChain 等大型框架。

- [ ] 📍 D40／D24 檢查點：開工前跟擁有者確認使用 Claude API（費用）或改用 Qwen＋bge-m3；若推翻，新增 ADR 並將 ADR-001／010／013 標為 Superseded
- [ ] 開工前走訪待決分支「client 的對話記憶與上下文管理」
- [ ] 薄介面：供應商實作只負責「訊息＋工具定義 → 模型回應」，循環邏輯與供應商無關（ADR-013）
- [ ] 循環設最大回合數；工具錯誤回填給模型，不中斷對話
- [ ] 測試：用假供應商重播固定回應驗證循環；實際呼叫 Claude 的測試在 CI 自動略過（D41）
- [ ] API key 只放環境變數，環境變數範本同步更新
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
