# 07: 預測 API 與容器化

**Branch:** feat/v0.2.2-predict-api
**Blocked by:** 06 模型選擇與成本法門檻
**Status:** done
**學習目標:** 模型服務化：輸入驗證、訓練與服務一致性，以及服務在依賴缺失時如何優雅降級。

**What to build:** `docker compose` 啟動後，任何人都可以對 `/predict` 送一筆或多筆原始感測值，取得故障機率、判定結果與模型版本；格式錯誤時回 422 並指出哪個欄位錯。`/health` 回報服務與模型是否已載入。API 本身不查資料庫，對外只有「原始讀值進、判定出」這個窄介面。ETL 也升級成可以用容器執行（D12），所有服務以 compose profiles 分組（D39）。

- [x] 輸入只接受原始感測值，衍生特徵由 Pipeline 計算（D20）
- [x] 支援單筆與批次，批次設上限，超過時回明確錯誤
- [x] 判定結果使用中繼資料中的成本法門檻
- [x] 模型檔不存在時：`/health` 回報不健康、`/predict` 回明確錯誤，服務不崩潰
- [x] 測試使用臨時訓練的小模型，不需真實資料即可在 CI 執行
- [x] API 與 ETL 的容器映像；compose profiles 分組；連線位址從環境變數讀取
- [x] README：啟動步驟與呼叫範例
- [x] 面試筆記補上本模組的設計取捨與 3 個追問

**完成備註（2026-11-25）：**
- 介面：`POST /predict` 收 `{"readings": [...]}`（1～`PREDICT_MAX_BATCH`＝1,000 筆，單筆即長度 1 的清單），回傳 `model_version`、`threshold` 與每筆的 `failure_probability`（不四捨五入）、`failure_predicted`（`>= threshold`）；`GET /health` 有模型 200、沒有 503（含原因）。格式錯誤與超過上限都回 422（`loc` 指出第幾筆、哪個欄位）。物理範圍引用 `etl.validate.RANGES`；不接受多餘欄位、不自動轉型。
- 載入：`api/model_store.py` 讀 `MODEL_DIR/current.json`；檢查門檻、`raw_input_columns`、`sklearn_version`（ADR-008），不合就 503。沒有模型時每次請求重試載入，模型出現後不用重啟；已載入的模型要 restart 才換。
- 容器：根目錄 `Dockerfile` 兩個 target（`api`、`etl`），python:3.11-slim、uid 1000 非 root、`.dockerignore` 白名單；模型以唯讀 volume 掛載。compose：mysql 無 profile（`docker compose up -d` 行為不變）、`--profile api`、`--profile etl run --rm etl`；容器內 `MYSQL_HOST=mysql`。requirements 拆成 `requirements/core.txt`、`requirements/api.txt`，根目錄 `requirements.txt` 用 `-r` 包含（版本只寫一次）；新增鎖版本 fastapi 0.165.0、uvicorn[standard] 0.54.0、pydantic 2.13.5、httpx 0.28.1（Python 3.11／3.14 皆有 wheel）。
- 雲端驗證：用 compose 起的 MySQL（新 volume）跑容器 ETL：run 1 載入 10,000 筆（339 筆故障）、再跑 skipped；容器內 `ml.select`（輸出到容器內 /tmp）數字與第 7 步相同（PR-AUC 0.8932、門檻 0.20）。API 容器 healthy；無模型的容器 503，91 秒後變 unhealthy。

