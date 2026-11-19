# 20: n8n 每日異常摘要

**Branch:** feat/v0.4.4-n8n-daily-anomaly-digest
**Blocked by:** 06 預測 API 與容器化、17 自寫 LLM client（工具呼叫循環）
**Blocks:** 23 作品集打磨與 demo
**Status:** todo
**學習目標:** 工作流平台的定位：排程與系統串接，以及何時該寫程式、何時該用低程式碼工具。

**What to build:** n8n 每天定時執行「查資料 → 預測 → LLM 產生摘要 → 寄出」，擁有者在 Mailpit 網頁看到摘要信；也可以手動觸發立即驗證。

- [ ] 開工前走訪待決分支「n8n 每日異常摘要的細節」（取數方式、使用的 LLM、摘要格式），與 D40 檢查點結論連動
- [ ] n8n 與 Mailpit 加入 compose profile（D35、D36）
- [ ] 工作流匯出 JSON 進 git，匯出檔不含任何憑證
- [ ] 任一步驟失敗時有明確的處理方式（例如寄出失敗通知）
- [ ] 文件說明如何切換成真實 SMTP
- [ ] 面試筆記：含「為什麼選 n8n 而不是 Dify」與 3 個追問
- [ ] M4 其餘票都完成時：打 tag `m4-workflow-llm`
