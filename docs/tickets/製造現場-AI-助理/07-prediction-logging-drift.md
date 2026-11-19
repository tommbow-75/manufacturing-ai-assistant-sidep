# 07: 預測紀錄與漂移偵測

**Branch:** feat/v0.2.3-prediction-logging-drift
**Blocked by:** 06 預測 API 與容器化
**Blocks:** 08 Streamlit 監控儀表板、12 MCP server 與 query_sql
**Status:** todo
**學習目標:** 用 PSI 衡量分佈漂移；以及為什麼「紀錄寫入失敗」不能拖垮主要功能。

**What to build:** 每次預測都寫進 MySQL 的 `prediction_logs`；MySQL 掛掉時預測照常回傳，只記一筆警告。`/metrics` 以訓練資料的分佈為基準，即時計算各輸入特徵與預測機率的 PSI，回傳 JSON 並標示穩定／注意／警示等級。附一支示範腳本，送入刻意偏移的資料，擁有者可以看到 PSI 從穩定變成警示。

- [ ] `prediction_logs` 資料表（含模型版本、輸入、機率、判定、時間），schema 文件與 ER 圖同步（D21）
- [ ] 整合測試：資料庫斷線時 `/predict` 仍回傳成功
- [ ] PSI 單元測試：相同分佈接近 0、明顯偏移超過門檻；分箱方式與門檻寫進文件
- [ ] 示範腳本與 README 操作步驟
- [ ] 實作時深入講解 PSI（白話、類比、實例、自我檢查題）
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
