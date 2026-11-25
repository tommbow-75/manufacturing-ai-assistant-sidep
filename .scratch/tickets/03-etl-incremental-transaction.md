# 03: ETL 增量跳過與交易保證

**Branch:** feat/v0.1.3-etl-incremental-transaction
**Blocked by:** 02 ETL 驗證分級與退回
**Status:** done
**學習目標:** 「增量」與「冪等」的差別，以及交易如何保證一次執行只有「完整成功」或「完全沒發生」。

**What to build:** 擁有者重跑同一份檔案時，ETL 比對檔案雜湊後直接記為 `skipped`，不讀任何一列；加 `--force` 可以強制重跑。修改 CSV 中的一筆數值後重跑，只有那一筆計為更新。整份檔案包在一個交易裡：中途失敗時，感測讀值表和退回表都完全沒有變動，但 `etl_runs` 仍留下 `failed` 紀錄與錯誤訊息（用另一條連線寫入）。

- [x] 檔案雜湊與上次成功執行相同時記為 `skipped`；`--force` 時全部計為未變動（D6、ADR-004）：只比對**最近一次** `success`；真實檔重跑 `skipped | file unchanged since run 1`，`--force` 為 `unchanged 10000`
- [x] 改一筆數值後重跑，該筆計為更新，其他列為未變動：真實檔改 UDI 2 扭力 → `updated 1 | unchanged 9999`
- [x] 單一交易（D9、ADR-005）：整合測試模擬中途失敗，證明資料完全不落地、`etl_runs` 有 `failed` 紀錄：以暫時的 CHECK 約束讓 MySQL 拒絕 UDI 6（建立 trigger 需 SUPER，見 interview-notes）；`success` 與資料同一個 commit，`failed` 由紀錄連線在撤回後寫入
- [x] 退回資料跟著同一個交易，失敗時不會留下半套的退回紀錄
- [x] 面試筆記：含「C 方案用流水號當進度標記為何會漏資料」對照題，以及「百萬筆時改用每批確認」的延伸題（`docs/interview-notes.md` M1-4）

**證明：** `.scratch/tickets/evidence/03-tests.png`（全部測試＋增量／交易／CLI 測試逐項）、`.scratch/tickets/evidence/03-real-data-incremental.png`（正式庫 factory、真實檔：首次載入 → skipped → `--force` → 改一筆 → 標頭缺欄 failed，以及 `etl_runs` 各狀態）
