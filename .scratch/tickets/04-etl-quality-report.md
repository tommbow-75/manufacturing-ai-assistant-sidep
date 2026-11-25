# 04: ETL 資料品質報告

**Branch:** feat/v0.1.4-etl-quality-report
**Blocked by:** 02 ETL 驗證分級與退回
**Status:** done
**學習目標:** 標籤雜訊，以及「可以清理訓練集、不能清理測試集」的原因（📌）。

**What to build:** 每次 ETL 結束時，擁有者在終端機看到品質報告摘要；同一份完整報告另存成 JSON 檔，並寫進該次 `etl_runs` 的品質報告欄位，之後用 SQL 就能查任何一次執行的品質狀況。報告列出所有警告級問題（照常寫入、不退回）：兩類標記不一致、序號字母跟 Type 不符、溫差異常，每類附筆數與範例 `udi`；另外列出各機台的故障率，確認「3 號機後段故障率上升」的情境成立。

- [x] `etl_runs` 新增 JSON 型別的品質報告欄位；schema 文件與 ER 圖同步；README 提醒要重建資料庫 volume 才會生效（D10）：`quality_report JSON NULL`，只有 `success` 有值；`docs/schema.md` 第 2、3 節；README 第 3 步的提醒（`docker compose down -v && docker compose up -d`，會清掉資料）
- [x] 警告級規則（D7）：只記錄、不退回、不修改資料；每種警告都有單元測試：`etl/quality.py`（`QualityReport.add` / `to_dict`），`tests/unit/test_quality.py` 17 個測試（含溫差 7.0／13.0 K 邊界、大小寫、不修改紀錄）；整合測試證明警告列照原值寫入。溫差區間 10 K ± 3σ 的依據寫在 `docs/schema.md` 第 8 節「警告級規則」
- [x] 終端摘要、JSON 檔、資料庫欄位三處內容一致：同一個 dict 寫進 `etl_runs.quality_report`、`RunSummary.quality_report`、`reports/quality/run_<id>.json`（`--report-dir` 可改），摘要由 `format_summary(dict)` 產生；整合測試比對三者解析後相等，CLI 測試比對印出的筆數與 JSON 檔。JSON 檔在 commit 後才寫，寫檔失敗不撤回資料（`report_file_error`）
- [x] 擁有者用真實資料跑完後，提交一份範例品質報告進 git：雲端以真實檔在重建後的 factory 執行，提交 `docs/sample-quality-report.json`（run 1）
- [x] 各機台故障率回填 schema 文件，確認 3 號機情境成立（ADR-003）：`docs/schema.md` 第 4 節。後段 3 號機 5.32%，其他機台 0.99%～2.12%（約後段平均 2.08% 的 2.6 倍）；前段 3 號機 4.28% 與其他機台無差別。注意：AI4I 本身後段故障就較少（4.70% → 2.08%），3 號機自身前後只升約 1 個百分點，情境應以「同時段跨機台比較」呈現
- [x] 📍 D18 檢查點：以實際筆數判斷第 ① 類（Machine failure=1 但無任何故障模式）是否遠多於預期；若是，停下來跟擁有者討論改採 B（未討論的假設 3）：**實際 9 筆**（佔 339 筆故障的 2.65%），UDI 1438、2750、4045、4685、5537、5942、6479、8507、9016，與 AI4I 已知的約 9 筆一致 → **不算遠多於預期，維持 D18-A（全部保留）**。另：第 ② 類 18 筆，全部是 RNF（RNF 共 19 筆，只有 UDI 3612 有標故障）
- [x] 📌 D18 深入講解：用實際資料列說明標籤雜訊，附自我檢查題：`docs/interview-notes.md` M1-5「觀念深入」（UDI 1438、4685、9016、1222、1303 的實際值，4 題自我檢查）
- [x] 面試筆記補上本模組的設計取捨與 3 個追問：`docs/interview-notes.md` M1-5
- [ ] 00–04 全部完成時：打 tag `m1-data`（待擁有者：PR 合併到 main 後打 tag）

**證明：** `.scratch/tickets/evidence/04-tests.png`（全部測試＋品質報告單元／整合測試逐項）、`.scratch/tickets/evidence/04-real-data-quality-summary.png`（重建後的正式庫 factory、真實檔：首次載入的品質摘要、再跑一次 skipped、報告檔）、`.scratch/tickets/evidence/04-sql-quality-report.png`（`JSON_EXTRACT` 查 `etl_runs.quality_report`：success 有值、skipped／failed 為 NULL；每次 success 的資料庫欄位 == JSON 檔，範例報告 == run 1）
