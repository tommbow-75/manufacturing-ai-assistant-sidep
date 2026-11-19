# 15: MVP 交付：跨工具問答與 README

**Branch:** feat/v0.3.6-mvp-release
**Blocked by:** 08 Streamlit 監控儀表板、13 MCP 預測工具、14 MCP search_sop 工具
**Blocks:** 23 作品集打磨與 demo
**Status:** todo
**學習目標:** 跨工具 Agent 問答的端到端驗收，以及「讓陌生人跑得起來」的文件工程。

**What to build:** 在 Claude Desktop 問「3 號機良率下降，可能是什麼原因？」，Claude 會組合 `query_sql`、`predict_machine_risk`、`search_sop`，給出有資料根據、引用 SOP 的回答。README 讓陌生人在乾淨環境照著跑完整條流程：架構圖、各元件啟動步驟、模擬欄位聲明。公開前由 Claude 列出所有 commit 供擁有者檢查，加上 MIT 授權（D42）。

- [ ] 跨工具問答成功，保存對話逐字稿或截圖
- [ ] README：架構圖、從零開始的啟動步驟（資料下載 → ETL → 訓練 → API → 索引 → MCP）、模擬欄位聲明
- [ ] 在乾淨的 WSL 發行版照 README 實跑驗證
- [ ] 所有測試通過、CI 綠燈
- [ ] 公開前檢查：列出全部 commit 紀錄與敏感資訊掃描結果，由擁有者確認；加入 MIT 授權
- [ ] 打 tag `m3-mvp`
- [ ] 面試筆記：MVP 整體架構的設計取捨與 3 個追問
