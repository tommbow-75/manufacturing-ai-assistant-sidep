# 製造現場 AI 助理（Manufacturing AI Assistant）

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

### 4. 執行 ETL

（開發中）

## 文件

| 文件 | 內容 |
|---|---|
| [`docs/ai4i-data-guide.html`](docs/ai4i-data-guide.html) | 資料集說明：欄位意義、故障模式、衍生特徵 |
| [`docs/data-sources.md`](docs/data-sources.md) | 資料來源與授權 |
| [`docs/schema.md`](docs/schema.md) | 資料表設計、ER 圖、模擬欄位規則、冪等寫入 |
| [`docs/interview-notes.md`](docs/interview-notes.md) | 各模組設計取捨與面試追問清單 |

## 關於模擬欄位

AI4I 是合成資料，沒有機台編號與時間戳記。本專案的 `machine_id`、`reading_ts` 為**依固定規則產生的模擬欄位**，其中「3 號機後段故障率上升」是為了展示跨工具查詢而**刻意設計的情境**，規則見 [`docs/schema.md`](docs/schema.md) 第 4 節。感測數值與故障標記均未修改。
