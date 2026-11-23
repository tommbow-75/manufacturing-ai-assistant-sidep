# 製造現場 AI 助理（Manufacturing AI Assistant）

[![tests](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml/badge.svg)](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml)

以公開製造資料集（AI4I 2020）實作「資料管線 → 預測模型 → API／儀表板 → LLM 助理」的完整流程，情境設定在 PCB／電子製造現場。

> 開發中，目前進度：**M1 資料線**。

## 環境需求

- Windows + WSL2（Ubuntu），或任一 Linux
- Docker Desktop（WSL2 需開啟 WSL Integration）
- Python 3.11+
- 專案請放在 WSL 檔案系統內（例如 `~/projects/`），不要放在 `/mnt/c/`

## 快速開始

### 1. 下載資料

依 [`docs/data-sources.md`](docs/data-sources.md) 下載 AI4I 2020，放到 `data/raw/ai4i2020.csv`。

### 2. 設定環境變數

```bash
cp .env.example .env
```

打開 `.env`，把兩個密碼改成自己的值。若本機已有 MySQL 佔用 3306，把 `MYSQL_PORT` 改成 3307。

### 3. 啟動 MySQL

```bash
docker compose up -d
```

第一次啟動會自動建立資料表（`db/init/01_schema.sql`）。確認狀態為 `healthy`：

```bash
docker compose ps
```

確認資料表已建立：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -e "SHOW TABLES;"'
```

應看到 `etl_rejects`、`etl_runs`、`machines`、`sensor_readings` 四張表。

### 4. 安裝 Python 套件

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

之後每次開新的終端機，都要先 `source .venv/bin/activate`。

### 5. 執行 ETL

在專案根目錄、已啟用虛擬環境的狀態下執行：

```bash
python -m etl.load data/raw/ai4i2020.csv
```

預期輸出（第一次）：

```
run 1: success | read 10000 | inserted 10000 | updated 0 | unchanged 0
```

同一份檔案再跑一次，資料不會重複寫入（冪等）：

```
run 2: success | read 10000 | inserted 0 | updated 0 | unchanged 10000
```

確認資料筆數與各機台分佈：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -e "SELECT machine_id, COUNT(*) AS n, SUM(machine_failure) AS failures FROM sensor_readings GROUP BY machine_id;"'
```

CSV 中有無法轉換的值（例如扭力欄位是文字）時，ETL 會中止並指出行號，這次執行的資料不會寫入任何一筆：

```
ETL stopped: line 4: Torque [Nm] has invalid value 'abc'
```

> 目前遇到壞資料會整批中止；之後會改成把壞資料退回 `etl_rejects`、其他資料照常寫入。

## 測試

測試分兩層：

| 層 | 位置 | 需要 MySQL | 說明 |
|---|---|---|---|
| 單元測試 | `tests/unit/` | 不需要 | 純邏輯，任何時候都能跑 |
| 整合測試 | `tests/integration/` | 需要 | 連到獨立的測試資料庫 `factory_test`，不碰正式資料 |

第一次跑整合測試前（或 schema 有修改後），先建立測試資料庫。腳本會用 root 帳號**刪除並重建** `MYSQL_TEST_DATABASE`，再載入與正式庫相同的建表 SQL：

```bash
python -m scripts.setup_test_db
```

跑全部測試：

```bash
pytest
```

- MySQL 沒啟動時，整合測試會**自動略過**，結尾的 `SKIPPED` 會寫出原因。
- 只跑單元測試：`pytest tests/unit`
- 標記 `ollama`、`claude` 的測試，在沒有設定 `OLLAMA_BASE_URL`、`ANTHROPIC_API_KEY` 時自動略過。

**CI**：每次 push 和 PR，GitHub Actions 會啟動 MySQL 8.4、建立測試資料庫，再跑全部測試（`.github/workflows/tests.yml`）。CI 設定 `REQUIRE_INTEGRATION=1`：MySQL 起不來時直接失敗，不會因為全部略過而顯示綠燈。資料庫密碼在每次執行時隨機產生，不寫進 git。

## 文件

| 文件 | 內容 |
|---|---|
| [`docs/ai4i-data-guide.html`](docs/ai4i-data-guide.html) | 資料集說明：欄位意義、故障模式、衍生特徵 |
| [`docs/data-sources.md`](docs/data-sources.md) | 資料來源與授權 |
| [`docs/schema.md`](docs/schema.md) | 資料表設計、ER 圖、模擬欄位規則、冪等寫入 |
| [`docs/interview-notes.md`](docs/interview-notes.md) | 各模組設計取捨與面試追問清單 |

## 資料來源與引用

本專案使用 AI4I 2020 Predictive Maintenance Dataset，以 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授權：

> AI4I 2020 Predictive Maintenance Dataset [Dataset]. (2020). UCI Machine Learning Repository. https://doi.org/10.24432/C5HS5C.

本專案新增了模擬的機台編號與時間欄位（見下節），未修改任何原始數值。詳見 [`docs/data-sources.md`](docs/data-sources.md)。

## 關於模擬欄位

AI4I 是合成資料，沒有機台編號與時間戳記。本專案的 `machine_id`、`reading_ts` 為**依固定規則產生的模擬欄位**，其中「3 號機後段故障率上升」是為了展示跨工具查詢而**刻意設計的情境**，規則見 [`docs/schema.md`](docs/schema.md) 第 4 節。感測數值與故障標記均未修改。
