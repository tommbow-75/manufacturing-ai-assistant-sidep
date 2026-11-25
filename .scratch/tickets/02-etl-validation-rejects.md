# 02: ETL 驗證分級與退回

**Branch:** feat/v0.1.2-etl-validation-rejects
**Blocked by:** 01 ETL 最窄路徑
**Status:** done
**學習目標:** 資料驗證的分級思維：ETL 只「擋」不「改」，要不要排除，留給下游決定。

**What to build:** 擁有者用一份刻意放了壞資料的 CSV 跑 ETL：錯誤級的資料被退回，連同 CSV 行號、原始內容與退回原因寫進 `etl_rejects`，其他資料照常寫入；終端機摘要多出「退回筆數」，`etl_runs` 也記錄同一個數字。驗證規則集中在一個「輸入一列 → 回傳通過或錯誤清單」的介面後面，之後新增規則不需要改動載入流程。

- [x] 錯誤級規則（D7）：缺值、型別錯誤、非法 Type、重複 `udi`、超出物理範圍（寬鬆標準，範圍值與依據寫進文件）：`etl/validate.py`，`docs/schema.md` 第 8 節；真實檔 0 筆退回
- [x] 每條規則都有單元測試，包含邊界值：`tests/unit/test_validate.py`
- [x] 退回資料保留行號、原始內容與原因，可以事後追查
- [x] 被退回的列不影響其他列的模擬欄位（沿用 01 的保證）
- [x] 整合測試使用約 10 行、刻意放了壞資料的假 CSV，驗證寫入筆數與退回筆數（D11）
- [x] 面試筆記：含「為什麼不主動修正資料（D7-C）」與 3 個追問

**證明：** `.scratch/tickets/evidence/02-tests.png`（全部測試）、`.scratch/tickets/evidence/02-real-data-rejects.png`（真實檔 0 筆退回；改壞 5 筆的副本，CLI 摘要與 `etl_rejects` 查詢結果）
