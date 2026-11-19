# 01: 專案骨架、測試分層與 CI

**Branch:** feat/v0.1.0-project-scaffold-ci
**Blocked by:** None
**Blocks:** 02 ETL 增量與冪等載入、09 SOP 範本與 MVP 文件
**Status:** todo
**學習目標:** 測試分層（單元 vs 整合）與 CI：把「在我電腦上能跑」變成「在乾淨環境也能跑」。

**What to build:** 擁有者在 WSL 建好虛擬環境、安裝依賴後，用一個指令跑完所有測試：MySQL 沒啟動時，整合測試自動略過並說明原因；MySQL 啟動後，整合測試連上獨立的 `factory_test` 資料庫並通過。推上 GitHub 後，Actions 自動啟動 MySQL 跑同一套測試，README 顯示測試狀態徽章。所有連線設定由一個共用的設定載入模組從環境變數讀取，後續每個模組都透過它取得設定。

- [ ] 確認 WSL 的 Python ≥ 3.11（未討論的假設 6），README「環境需求」寫明檢查方式
- [ ] 依賴清單鎖定版本，包含 D8 決定的 PyMySQL、python-dotenv、pytest
- [ ] 設定載入：缺必要變數時，錯誤訊息指名缺哪一個；程式碼中不出現任何密碼預設值
- [ ] `factory_test` 可用一個指令建立，schema 與正式庫一致；環境變數範本同步新增（只放假值）
- [ ] 整合測試標記機制：MySQL 連不上時自動略過、不算失敗（D11）
- [ ] 至少一個單元測試與一個整合測試（例如：測試庫連得上且四張表都存在）
- [ ] GitHub Actions：push／PR 觸發，以 MySQL 8.4 服務容器跑全部測試；預留 Ollama、Claude 相關測試自動略過的標記（D41）
- [ ] README 加上測試徽章與「如何跑測試」段落
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
