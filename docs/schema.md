# 資料表設計（Schema）

> 狀態：**已確認（2026-11-18）**。建表語法：`db/init/01_schema.sql`，MySQL 容器第一次啟動時自動執行。
> 欄位的物理意義請見 `docs/ai4i-data-guide.html`。

## 1. 設計決策摘要

| 決策 | 選擇 | 理由 |
|---|---|---|
| 分層 | 只存**清洗後**資料，壞資料進 `etl_rejects` | 資料量只有 1 萬筆，原始 CSV 永遠可重跑重建；少一層流程、好解釋 |
| 自然鍵 | `udi`（原始流水號）當主鍵 | 讓「同一筆資料」有唯一身分，是冪等寫入的基礎 |
| 冪等 | `INSERT ... ON DUPLICATE KEY UPDATE` + `row_hash` | 重跑時同一筆只會更新、不會多一列；內容沒變就不更新 |
| 數值型別 | 溫度、扭力用 `DECIMAL(5,1)` | 精確小數，避免 FLOAT 的 0.1 誤差影響 hash 與比對 |
| 機台編號 | `machine_id` 用整數 1–10 | 「3 號機」直接對應 `machine_id = 3`；避免與 Product ID 的 `M` 開頭混淆 |
| 模擬欄位 | `machine_id`、`reading_ts`，`machines` 整張表 | AI4I 沒有這些資訊；規則固定、可重現，並在欄位 COMMENT 標註 `SIMULATED` |

## 2. ER 圖

```mermaid
erDiagram
    machines ||--o{ sensor_readings : "produces"
    etl_runs ||--o{ sensor_readings : "last loaded"
    etl_runs ||--o{ etl_rejects : "rejected"

    machines {
        TINYINT machine_id PK "SIMULATED, 1-10"
        VARCHAR machine_name
        BOOLEAN is_simulated
    }
    sensor_readings {
        INT udi PK "natural key from CSV"
        VARCHAR product_id
        ENUM quality_type "L / M / H"
        TINYINT machine_id FK "SIMULATED"
        DATETIME reading_ts "SIMULATED"
        DECIMAL air_temp_k
        DECIMAL process_temp_k
        SMALLINT rotational_speed_rpm
        DECIMAL torque_nm
        SMALLINT tool_wear_min
        BOOLEAN machine_failure "prediction target"
        BOOLEAN twf
        BOOLEAN hdf
        BOOLEAN pwf
        BOOLEAN osf
        BOOLEAN rnf
        CHAR row_hash "SHA-256 of cleaned values"
        BIGINT etl_run_id FK
        DATETIME created_at
        DATETIME updated_at
    }
    etl_runs {
        BIGINT run_id PK
        VARCHAR source_file
        CHAR file_sha256
        ENUM status "running/success/failed/skipped"
        DATETIME started_at
        DATETIME finished_at
        INT rows_read
        INT rows_inserted
        INT rows_updated
        INT rows_unchanged
        INT rows_rejected
        TEXT error_message
    }
    etl_rejects {
        BIGINT reject_id PK
        BIGINT run_id FK
        INT line_no
        TEXT raw_line
        VARCHAR reason
        DATETIME created_at
    }
```

## 3. 各資料表

### `machines`（機台主檔，模擬）
10 台機台，`machine_id` 1–10，建表時一併寫入。整張表都是模擬資料（`is_simulated = TRUE`）。

### `sensor_readings`（感測資料，主要資料表）
一列＝一筆 AI4I 紀錄。原始欄位對照：

| 原始欄位 | 資料庫欄位 | 型別 |
|---|---|---|
| `UDI` | `udi` | INT UNSIGNED, **PK** |
| `Product ID` | `product_id` | VARCHAR(10) |
| `Type` | `quality_type` | ENUM('L','M','H') |
| `Air temperature [K]` | `air_temp_k` | DECIMAL(5,1) |
| `Process temperature [K]` | `process_temp_k` | DECIMAL(5,1) |
| `Rotational speed [rpm]` | `rotational_speed_rpm` | SMALLINT UNSIGNED |
| `Torque [Nm]` | `torque_nm` | DECIMAL(5,1) |
| `Tool wear [min]` | `tool_wear_min` | SMALLINT UNSIGNED |
| `Machine failure` | `machine_failure` | BOOLEAN |
| `TWF`/`HDF`/`PWF`/`OSF`/`RNF` | `twf`/`hdf`/`pwf`/`osf`/`rnf` | BOOLEAN |
| （衍生） | `machine_id`、`reading_ts` | 模擬，見第 4 節 |
| （ETL） | `row_hash`、`etl_run_id`、`created_at`、`updated_at` | 追蹤用 |

索引：
- `PRIMARY KEY (udi)`：冪等寫入的依據。
- `(machine_id, reading_ts)`：「某台機台在某段時間」的查詢，儀表板與 MCP `query_sql` 最常用。
- `(reading_ts)`：跨機台的時間區間查詢。

### `etl_runs`（ETL 執行紀錄）
每次執行一列。用來回答「這批資料什麼時候、從哪個檔案、寫了多少筆」。
`file_sha256` 用於增量判斷：檔案內容與上次成功執行相同時，狀態記為 `skipped`，不重新處理。

### `etl_rejects`（壞資料隔離）
驗證不通過的資料連同 CSV 行號、原始內容與原因寫進這裡，**其他資料照常載入**。

## 4. 模擬欄位規則（可重現）

AI4I 沒有機台與時間資訊。以下規則只**新增**欄位，**不修改**任何感測數值或故障標記。

### `reading_ts`
```
reading_ts = 2026-10-01 00:00:00 + (udi − 1) 分鐘
```
1 萬筆約涵蓋 7 天（最後一筆為 2026-10-07 22:39）。依 UDI 順序視為時間順序。

### `machine_id`（方案 B：有偏重的分配）
目的：讓「3 號機良率下降」成為一個可以被查詢、被解釋的展示情境。

```
對每一筆資料，用 (seed=42, udi) 產生該筆專屬的亂數：
  若 machine_failure = 1 且 udi > 5000：
      p = 0.4 × (udi − 5000) / 5000      # 從第 4 天起，由 0 線性升到 0.4
      以機率 p 指派給 3 號機
  其餘情況：在 1–10 號機中平均隨機指派
```

設計重點：
- **每筆的亂數只取決於 `(seed, udi)`**，不受其他列影響。即使某一列被修正或被退回，其他列的機台編號也不會跟著變動。
- 效果是：前 3.5 天各機台故障率相近；之後 3 號機分到的故障資料逐漸變多，看起來就像「3 號機良率逐漸下降」。
- 實際各機台故障率，在 ETL 完成後回填到本文件。

> ⚠️ 這是**刻意設計的展示情境**，不是資料本身的發現。README 與 demo 中必須明講。

## 5. 冪等寫入的運作方式

1. ETL 對每筆資料算 `row_hash`（SHA-256），作為這一列內容的「指紋」。
   - **包含**：14 個清洗後的原始欄位，加上 2 個模擬欄位（`machine_id`、`reading_ts`）。模擬規則改變時，受影響的列會被判定為「更新」，資料庫才會寫入新值。
   - **不包含**：`etl_run_id`、`created_at`、`updated_at`。它們記錄「何時、由哪次執行寫入」，不是資料內容；放進去會讓每次重跑都變成「更新」。
2. 以 `udi` 寫入：
   ```sql
   INSERT INTO sensor_readings (...) VALUES (...) AS new
   ON DUPLICATE KEY UPDATE
       air_temp_k = IF(sensor_readings.row_hash <> new.row_hash, new.air_temp_k, sensor_readings.air_temp_k),
       ...,
       row_hash   = new.row_hash;   -- 必須放最後
   ```
   `AS new` 是 MySQL 8.0.19 起的列別名寫法；舊寫法 `VALUES(col)` 在 8.0.20 起已被標為棄用。
3. MySQL 回傳的影響列數：新增 = 1、內容有變而更新 = 2、完全相同 = 0。ETL 據此統計 `rows_inserted / rows_updated / rows_unchanged`。

已在 MySQL 8.4 實測：同一筆寫兩次，第二次影響列數為 0，表內仍只有 1 列；內容改變時影響列數為 2。

> 注意：MySQL 的 `UPDATE` 由左到右套用，`row_hash` 若先被更新，後面的 `IF` 就會判斷成「沒變」。所以 `row_hash` 一定要放在最後。

## 6. 資料庫層的防線

- `quality_type` 為 ENUM，MySQL 8 預設嚴格模式下，寫入 `X` 這類非法值會直接報錯（已實測）。
- 數值欄位 `UNSIGNED`：負的轉速、刀具磨耗寫不進去。
- 外鍵：`machine_id` 必須存在於 `machines`。

這些是**最後一道防線**；正常情況下 ETL 會先驗證，不合格的資料進 `etl_rejects`，不會送到資料庫才報錯。

## 7. 重設資料庫

`db/init/` 的腳本**只在資料庫 volume 是空的時候**執行。修改 schema 後要重建：

```bash
docker compose down -v && docker compose up -d
```

`-v` 會刪除所有資料，之後需重跑 ETL。
