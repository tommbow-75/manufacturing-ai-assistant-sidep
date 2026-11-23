# 19: 對話紀錄與成效追蹤（MongoDB）

**Branch:** feat/v0.4.2-conversation-log-mongodb
**Blocked by:** 18 自寫 LLM client（工具呼叫循環）
**Status:** todo
**學習目標:** 文件資料庫 vs 關聯式資料庫的取捨，以及 AI 工具的成效追蹤指標。

**What to build:** client 的每次對話（每輪訊息、工具呼叫的參數與結果、耗時、供應商與模型）都存進 MongoDB。擁有者執行一個報表指令，看到成效指標：工具呼叫成功率、平均回合數、各供應商與模型的延遲。MongoDB 掛掉時對話照常進行。

- [ ] MongoDB 加入 compose profile，連線設定只放環境變數（D37、ADR-012）
- [ ] 文件結構設計寫進 schema 文件，說明跟 MySQL `prediction_logs` 的差異
- [ ] 報表用聚合查詢產出
- [ ] 寫入失敗不影響對話；整合測試在 MongoDB 未啟動時自動略過
- [ ] 面試筆記：含「為什麼對話紀錄放 MongoDB、預測紀錄放 MySQL」
