# 16: MVP 交付：跨工具問答與 README

**Branch:** chore/v0.3.6-mvp-release
**Blocked by:** 09 Streamlit 監控儀表板、14 MCP 預測工具、15 MCP search_sop 工具
**Status:** doing
**學習目標:** 跨工具 Agent 問答的端到端驗收，以及「讓陌生人跑得起來」的文件工程。

**What to build:** 在 Claude Desktop 問「3 號機良率下降，可能是什麼原因？」，Claude 會組合 `query_sql`、`predict_machine_risk`、`search_sop`，給出有資料根據、引用 SOP 的回答。README 讓陌生人在乾淨環境照著跑完整條流程：架構圖、各元件啟動步驟、模擬欄位聲明。公開前由 Claude 列出所有 commit 供擁有者檢查，加上 MIT 授權（D42）。

- [x] 跨工具問答成功，保存對話逐字稿或截圖（2026-12-10 擁有者在 Claude Desktop 問「3 號機良率下降，可能是什麼原因？」，逐字稿與檢核在 `docs/demo/cross-tool-qa.md`：第 1 輪達成 4／5 點，目前風險要追問才補上；追問的 SOP 引用有一處把兩列條件混在一起，已記錄）
- [x] README：架構圖、從零開始的啟動步驟（資料下載 → ETL → 訓練 → API → 索引 → MCP）、模擬欄位聲明（README 開頭：Mermaid 架構圖、元件表、「從零開始：完整流程總覽」表、模擬欄位聲明；第 15 步新增〈跨工具問答〉）
- [x] 所有測試通過、CI 綠燈（PR #19 的 CI 通過：單元測試＋MySQL 整合測試，`REQUIRE_INTEGRATION=1`；之後的 commit 只改文件）
- [x] 公開前檢查：列出全部 commit 紀錄與敏感資訊掃描結果，由擁有者確認；加入 MIT 授權（MIT `LICENSE` 已加入。2026-12-10 擁有者確認掃描報告：85 個 commit 的內容與歷史中沒有秘密；21 個 GitHub 網頁產生的 commit 帶有擁有者的 email，決定採用做法 A：在 GitHub 設定隱藏 email，不改寫歷史；`.scratch/` 保留作為開發紀錄，README〈文件〉加上說明）
- [x] 面試筆記：MVP 整體架構的設計取捨與 3 個追問（`docs/interview-notes.md` M3-7）
- [ ] 10–16 全部完成時：打 tag `m3-mvp`（待 PR #19 合併後，打在 main 的合併 commit 上）

**備註（ticket 16）：** 依 ticket 12 的評估（`granite-embedding:278m`），切塊方式改成 fixed：新增 `SOP_CHUNKING`（預設 fixed），`search_sop`、`rag.index`、`rag.search` 都依它選索引。擁有者本機要跑一次 `python -m rag.index` 建立 fixed 索引。
