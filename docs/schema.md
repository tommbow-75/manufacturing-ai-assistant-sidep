# 資料表設計（Schema）

> 狀態：**已確認（2026-11-18）**；2026-11-25 新增 `prediction_logs`（ticket 08）。建表語法：`db/init/01_schema.sql`、`db/init/02_prediction_logs.sql`，MySQL 容器第一次啟動時依檔名順序自動執行；已經有資料的資料庫怎麼加新表見第 7 節。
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
| 預測紀錄 | `prediction_logs` 一筆讀值一列，輸入拆成各自欄位 | 漂移偵測（`/metrics`）、`query_sql`（13）直接用 SQL 讀，儀表板（09）經 `/metrics` 顯示；見第 3 節 |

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
        JSON quality_report "success only, etl/quality.py"
    }
    etl_rejects {
        BIGINT reject_id PK
        BIGINT run_id FK
        INT line_no
        TEXT raw_line
        VARCHAR reason
        DATETIME created_at
    }
    prediction_logs {
        BIGINT log_id PK
        CHAR request_id "UUID of one POST /predict"
        SMALLINT item_index "position in that request"
        DATETIME predicted_at "ms precision"
        VARCHAR model_version
        ENUM quality_type "L / M / H"
        DOUBLE air_temp_k
        DOUBLE process_temp_k
        SMALLINT rotational_speed_rpm
        DOUBLE torque_nm
        SMALLINT tool_wear_min
        DOUBLE failure_probability
        DOUBLE threshold
        BOOLEAN failure_predicted
    }
```

`prediction_logs` 刻意**沒有外鍵**：API 收的是現場送來的讀值（D20），不一定對應到 `sensor_readings` 的任何一筆，也沒有機台編號；預測紀錄也不能因為別的表出問題而寫不進去。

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
`file_sha256` 用於增量判斷：檔案內容與**最近一次** `success` 執行相同時，狀態記為 `skipped`，一列都不讀（`--force` 可強制處理）。只看最近一次，是因為中間若載入過別的檔案，資料庫已經不等於那份舊檔。

`status` 的四種值（D6、D9）：

| 狀態 | 何時出現 | 計數欄位 | 由哪條連線寫入 |
|---|---|---|---|
| `running` | 開始處理時先寫入，取得 `run_id` | 0 | 執行紀錄連線（autocommit） |
| `success` | 全部列（含退回）寫完 | 本次的實際筆數 | **資料交易本身**：與資料列、退回列同一個 commit |
| `failed` | 處理途中任何錯誤（標頭缺欄、資料庫拒絕寫入、連線中斷…），資料交易已撤回 | 0（資料已撤回，沒有任何一筆留下）；原因在 `error_message` | 執行紀錄連線，在資料交易撤回**之後** |
| `skipped` | 檔案雜湊與最近一次 `success` 相同，且沒有 `--force` | 0 | 執行紀錄連線，直接以 `skipped` 寫入 |

為什麼要兩條連線、順序為何重要：
- 資料交易撤回時，同一條連線寫的東西全部消失；`failed` 紀錄必須用**另一條**自動確認的連線寫，才會留下來（ADR-005）。
- `sensor_readings`、`etl_rejects` 的外鍵指向 `etl_runs.run_id`。資料交易每插入一列子表，就對那一列 `etl_runs` 取**共享鎖**，直到交易結束。這時另一條連線若去 `UPDATE` 同一列，會一直等鎖（預設 50 秒後 `Lock wait timeout`）。所以：失敗時**先撤回並關閉**資料連線、再寫 `failed`；成功時 `success` 直接在資料交易裡寫，紀錄連線完全不碰這一列。
- `success` 跟資料同一個 commit，因此不會出現「資料已寫入、狀態還是 `running`」的情況。殘留的 `running` 只代表一種情況：程式在 commit 之前被強制中止（當機、`kill -9`、Ctrl+C）。MySQL 會在連線中斷時自動撤回那個交易，所以這一列的意義是「這次執行沒有留下任何資料」；下次執行照常處理（只有 `success` 會被拿來比對）。可以用 `SELECT * FROM etl_runs WHERE status = 'running' AND started_at < NOW() - INTERVAL 1 HOUR` 找出來。

`quality_report`（JSON，D10）：該次執行的**品質報告**，內容見第 8 節「警告級規則」與 `docs/sample-quality-report.json`（真實檔第一次載入的完整報告）。
- 只有 `success` 有值；`skipped`（一列都沒讀）、`failed`（資料已撤回）、`running` 都是 `NULL`。
- 跟資料、`success` 標記寫在**同一個交易**：有資料就一定有報告，撤回時一起消失。
- 同一個 dict 也放在 `RunSummary.quality_report`、另存成 `reports/quality/run_<run_id>.json`（`--report-dir` 可改位置；`reports/` 不進 git），終端機摘要也由它產生，三處內容一致。
- JSON 檔在 commit **之後**才寫：寫檔失敗（磁碟滿、沒有權限）時，執行仍是 `success`，終端機印出原因並提示報告在 `etl_runs.quality_report`。資料庫是正本、檔案是方便閱讀的副本，不能因為副本寫不出來就撤回已確認的資料。
- `--force` 重跑時，報告涵蓋檔案中**所有**通過驗證的列（不只是新增／更新的列），因為報告描述的是「這份檔案的品質」。
- 用 SQL 查（M3 時 LLM 可透過 `query_sql` 回答資料品質問題）：
  ```sql
  SELECT run_id,
         JSON_EXTRACT(quality_report, '$.warnings.failure_without_mode.count')       AS failure_without_mode,
         JSON_EXTRACT(quality_report, '$.warnings.mode_without_failure.by_mode.rnf') AS rnf_without_failure
  FROM etl_runs WHERE status = 'success';
  ```

### `etl_rejects`（壞資料隔離）
驗證不通過的資料連同 CSV 行號、原始內容與原因寫進這裡，**其他資料照常載入**。規則見第 8 節。
- `line_no`：該筆在 CSV 的行號（標頭＝第 1 行，空白行也算行數），跟編輯器顯示的一致。
- `raw_line`：檔案中原本的那一行文字（去掉換行符號），不是清洗後的值。
- `reason`：所有錯誤原因，以 `; ` 串接；超過 255 字元時截斷並以 `...` 結尾（完整內容仍可由 `raw_line` 重新檢查）。

### `prediction_logs`（預測紀錄，D21、ticket 08）
`POST /predict` 每回答一筆讀值就寫一列，`GET /metrics` 用它算漂移（PSI），儀表板（09）經 `/metrics` 顯示、`query_sql`（13，白名單內）讓 LLM 查詢。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `log_id` | BIGINT UNSIGNED, **PK**, AUTO_INCREMENT | 寫入順序；`/metrics` 取「最近 N 筆」就是依它由大到小 |
| `request_id` | CHAR(36) | 該次 `POST /predict` 的 UUID（v4），同一批讀值共用；回應本文也有這個值 |
| `item_index` | SMALLINT UNSIGNED | 這筆讀值在該次請求中的位置（從 0 算），跟回應 `predictions` 的順序相同 |
| `predicted_at` | DATETIME(3) | 寫入時間（毫秒），MySQL 伺服器時鐘（compose 設 `Asia/Taipei`，同 `etl_runs`） |
| `model_version` | VARCHAR(64) | 算出這筆機率的模型版本 |
| `quality_type` … `tool_wear_min` | 同 API 的 6 個原始欄位 | 模型**實際收到**的讀值；溫度、扭力用 `DOUBLE`（見下） |
| `failure_probability` | DOUBLE | 回傳給呼叫端的機率，不四捨五入 |
| `threshold` | DOUBLE | 當時模型的成本法門檻 |
| `failure_predicted` | BOOLEAN | `failure_probability >= threshold` |

索引：
- `UNIQUE (request_id, item_index)`：同一批的同一個位置只會有一列，也讓「這一批的第幾筆」可以直接查。
- `(model_version, log_id)`：`/metrics` 的查詢「這個版本最近 500 筆」走這個索引，不用掃全表。
- `(predicted_at)`：儀表板與 LLM 最常問「某段時間」的預測。

設計取捨：
- **輸入拆成各自欄位，不存 JSON**：D20 把輸入固定為 6 個原始欄位，欄位型別由資料庫把關；`AVG(air_temp_k)`、`WHERE tool_wear_min > 200` 這種查詢，LLM（`query_sql`）和儀表板都寫得出來、寫得對，`JSON_EXTRACT` 容易寫錯也用不到索引。代價是輸入欄位改變時要 `ALTER TABLE`（新增可為 NULL 的欄位）；JSON 欄位可以不改表，但 schema 就變成「靠約定」。
- **只存原始讀值，不存衍生特徵**：溫差、功率、磨耗 × 扭力由 `/metrics` 用模型 Pipeline 自己的特徵步驟重算，跟訓練時的算法是同一份（training-serving skew 的防線，見 interview-notes M2-3）。
- **溫度、扭力用 `DOUBLE` 而不是 `DECIMAL(5,1)`**：API 接受超過 1 位小數的讀值（`sensor_readings` 用 DECIMAL 是為了雜湊與比對，這裡沒有這個需求）；存成 DECIMAL(5,1) 會默默四捨五入，紀錄就不再是「模型看到的值」。
- **記 `request_id`**：同一批讀值可以串起來（例如儀表板一次送 10 台機台），呼叫端也能用回應裡的 `request_id` 回頭查紀錄。用 UUID 而不是自動編號，因為它在 API 回應時就要產生，不能等資料庫。
- **寫入方式（D21：寫入失敗不影響預測）**：API 在回應送出**之後**才寫（FastAPI `BackgroundTasks`），每次開一條短連線（連線逾時 2 秒、讀寫逾時 5 秒），整批讀值用一個交易寫入。資料庫掛掉時只記一行警告 `prediction log not written (...)`，回應不受影響；那一批紀錄就遺失了（不重試、不排隊），所以 `prediction_logs` 是「盡力而為」的監控資料，不是帳務紀錄。

查詢範例（每一批的筆數、平均溫度與磨耗、警報數）：
```sql
SELECT request_id, COUNT(*) AS readings, ROUND(AVG(air_temp_k), 1) AS avg_air_temp_k,
       ROUND(AVG(tool_wear_min)) AS avg_tool_wear_min, SUM(failure_predicted) AS alarms,
       MIN(predicted_at) AS predicted_at
FROM prediction_logs GROUP BY request_id ORDER BY MIN(log_id);
```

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

### 實際各機台故障率（真實檔 `ai4i2020.csv`，2026-11-23 回填）

來源：品質報告的 `failure_rate_by_machine`（`docs/sample-quality-report.json`）。前段＝`udi ≤ 5000`、後段＝`udi > 5000`（第 4 天起，偏重開始的位置）。

| 機台 | 全期（筆數／故障／故障率） | 前段 | 後段 |
|---|---|---|---|
| 1 | 990／34／3.43% | 485／25／5.15% | 505／9／1.78% |
| 2 | 1,012／33／3.26% | 491／23／4.68% | 521／10／1.92% |
| **3** | **980／47／4.80%** | **491／21／4.28%** | **489／26／5.32%** |
| 4 | 977／32／3.28% | 468／22／4.70% | 509／10／1.96% |
| 5 | 1,034／29／2.80% | 535／19／3.55% | 499／10／2.00% |
| 6 | 1,021／32／3.13% | 511／26／5.09% | 510／6／1.18% |
| 7 | 964／29／3.01% | 484／20／4.13% | 480／9／1.87% |
| 8 | 976／35／3.59% | 505／25／4.95% | 471／10／2.12% |
| 9 | 1,017／34／3.34% | 512／29／5.66% | 505／5／0.99% |
| 10 | 1,029／34／3.30% | 518／25／4.83% | 511／9／1.76% |
| 全部 | 10,000／339／3.39% | 5,000／235／4.70% | 5,000／104／2.08% |

**情境成立（ADR-003）**：後段 3 號機 5.32%，其他 9 台是 0.99%～2.12%，約為全廠後段平均（2.08%）的 2.6 倍；前段 3 號機 4.28%，跟其他機台（3.55%～5.66%）沒有差別。

要注意的地方：AI4I 本身**後段的故障就比較少**（全部 4.70% → 2.08%，這是原始資料的分佈，跟模擬無關）。所以 3 號機「自己跟自己比」只上升約 1 個百分點（4.28% → 5.32%），明顯的是「後段跟其他機台比」：其他機台都在下降，只有 3 號機上升。展示時應該用「同一時段跨機台比較」來講這個情境，而不是只看 3 號機自己的前後變化。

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

這些是**最後一道防線**；正常情況下 ETL 會先驗證（第 8 節），不合格的資料進 `etl_rejects`，不會送到資料庫才報錯。

## 7. 重設資料庫與新增資料表

`db/init/` 的腳本**只在資料庫 volume 是空的時候**執行，依檔名順序（`01_schema.sql` → `02_prediction_logs.sql`）。修改既有資料表後要重建：

```bash
docker compose down -v && docker compose up -d
```

`-v` 會刪除所有資料，之後需重跑 ETL。

**只新增資料表時不用清資料**：新表放在新的檔案（例如 `02_prediction_logs.sql`），用 `CREATE TABLE IF NOT EXISTS`。已經有資料的資料庫，用應用程式帳號手動套用一次（`etl_user` 在 compose 建立時就有 `factory` 的全部權限，包含建表，不需要 root）：

```bash
docker compose exec -T mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' < db/init/02_prediction_logs.sql
```

重複執行不會出錯也不會改動任何東西（表已存在時只產生一個 note）。空的 volume 則由容器自動執行，兩條路得到同一個 schema。測試資料庫用 `python -m scripts.setup_test_db` 重建，它同樣依檔名順序載入 `db/init/*.sql` 全部檔案。

這跟 D10（`etl_runs` 加 `quality_report` 欄位，當時資料庫是空的，直接改 `01_schema.sql`）的差別：那時沒有資料要保護；現在擁有者的正式庫已經有資料，所以「新表放新檔、可重複執行」，不要求 `down -v`。

**唯讀帳號（ticket 13，D31、ADR-011）**：`db/init/03_readonly_user.sh` 在 `01`、`02` 之後執行，建立 MCP 工具 `query_sql` 用的唯讀帳號 `MYSQL_READONLY_USER`：只對 `sensor_readings`、`machines`、`etl_runs`、`prediction_logs` 有 SELECT，**不含 `etl_rejects`**（`raw_line` 是來源檔案原文）。密碼只來自環境變數。已經有資料的資料庫套用方式見 `docs/setup-guide.md` 第 15 步（`docker compose exec -T mysql sh /docker-entrypoint-initdb.d/03_readonly_user.sh`，可重複執行）；測試資料庫由 `python -m scripts.setup_test_db` 授權。新增資料表時要一併決定唯讀帳號能不能讀：能讀就同時更新 `mcp_server/sql_guard.py` 的 `ALLOWED_TABLES`、這支腳本的 `READONLY_TABLES` 和 `mcp_server/schema_doc.py` 的欄位說明（單元與整合測試會比對三者與實際資料表）。

## 8. 驗證規則

程式：`etl/validate.py`（`RowValidator().check(一列原始值)` → 通過時回傳清洗後的值，否則回傳**所有**錯誤原因）。每次執行建立一個驗證器，因為「重複 udi」要跨列判斷。新增規則只改這個模組，載入流程不用動。

### 分級（D7）

| 等級 | 項目 | 處理 |
|---|---|---|
| **錯誤** | 缺值、型別錯誤、非法 Type、重複 `udi`、超出物理範圍 | 退回：寫進 `etl_rejects`，不寫入 `sensor_readings` |
| 警告 | 標記不一致、Product ID 字母與 Type 不符、溫差異常 | 照常寫入，列進品質報告（`etl/quality.py`） |

ETL **只擋不改**（D7-C）：不補值、不四捨五入、不猜正確答案。要不要排除，留給下游決定。

### 錯誤級規則

| 規則 | 適用欄位 | 退回條件（reason 範例） |
|---|---|---|
| 缺值 | 全部 14 欄 | 空字串、只有空白，或該列欄位數比標頭少（`Torque [Nm]: missing value`） |
| 整數格式 | UDI、轉速、刀具磨耗 | 不是「可帶正負號的純數字」（`not an integer: '3.5'`）。`1_000` 這種只有 Python 認得的寫法也擋 |
| 小數格式 | 兩個溫度、扭力 | 不是純數字或「數字.數字」；`NaN`、`Infinity`、`4e1` 都擋（`not a decimal number: 'abc'`） |
| 小數位數 | 兩個溫度、扭力 | 超過 1 位小數且不是尾數 0（`more than 1 decimal place: '42.85'`）。**退回而不是四捨五入**，因為 `DECIMAL(5,1)` 會默默把 42.85 存成 42.9；`42.80` 視為 42.8 照常通過 |
| 旗標 | Machine failure、TWF、HDF、PWF、OSF、RNF | 只接受 `0`、`1`（`flag must be 0 or 1, got '2'`） |
| 非法 Type | Type | 只接受大寫 `L`、`M`、`H`（`must be L, M or H, got 'X'`） |
| 長度 | Product ID | 超過 10 字元（欄位是 `VARCHAR(10)`） |
| 欄位過多 | 整列 | 值的個數比標頭多（`row has 1 value(s) more than the header`） |
| 重複 udi | UDI | 同一個檔案中第二次（含之後）出現的 udi 退回、第一次保留（`UDI: duplicate of line 3`）。第一次出現的那列即使因其他原因被退回，udi 仍算「出現過」 |
| 物理範圍 | 見下表 | 超出上下限（含邊界值即通過）（`out of range 0.0 to 200.0: '999'`） |

值前後的空白會先去掉再檢查（空白不是資料內容）。一列可以同時有多個錯誤，全部列出，依欄位順序。

**整批錯誤**（不是逐列退回）：標頭缺少任何一個必要欄位時，整個檔案不處理，回報 `line 1: missing column(s): ...`。

### 物理範圍（寬鬆標準）

原則：**寬到不會誤擋真實資料**，只抓「不可能是這台機器讀值」的值，例如打錯字（扭力 999）、單位搞錯（製程溫度寫成攝氏 35.5）。上下限都包含在內。

| 欄位 | 下限 | 上限 | AI4I 實際值域（10,000 筆） | 依據 |
|---|---|---|---|---|
| UDI | 1 | 99,999,999 | 1–10,000 | 流水號必須是正整數；上限讓模擬時間 `reading_ts`（第 udi 分鐘）落在約 190 年內，不會超出 `DATETIME` 範圍 |
| Air temperature [K] | 250.0 | 350.0 | 295.3–304.5 | 資料集以 300 K 為中心、標準差約 2 K 產生。250–350 K（約 −23～77 °C）涵蓋任何室內廠房；攝氏數值（如 25.0）會被擋 |
| Process temperature [K] | 250.0 | 400.0 | 305.7–313.8 | 約為環境溫度 + 10 K、標準差約 1 K。上限放寬到 400 K（約 127 °C），留給加工發熱 |
| Rotational speed [rpm] | 0 | 10,000 | 1,168–2,886 | 由約 2,860 W 功率加雜訊推算。0 代表主軸停止，物理上可能；上限約為實際最大值的 3.5 倍 |
| Torque [Nm] | 0.0 | 200.0 | 3.8–76.6 | 以 40 Nm 為中心、標準差約 10 Nm，資料集說明「沒有負值」。上限約為實際最大值的 2.6 倍 |
| Tool wear [min] | 0 | 1,000 | 0–253 | 每次加工依品質等級加 5／3／2 分鐘，約 200–240 分鐘換刀（TWF）。上限約為 4 倍 |

資料集的產生方式見 `docs/ai4i-data-guide.html` 與 UCI 頁面說明。**已用真實檔 `ai4i2020.csv` 驗證：10,000 筆全數通過、0 筆退回。**

### 警告級規則（品質報告）

程式：`etl/quality.py`（`QualityReport().add(通過驗證的紀錄)` → `to_dict(...)`）。只對**通過驗證**的列檢查；**只記錄、不退回、不修改資料**（D7）。每條規則在報告裡都有筆數與範例 `udi`（最小的 10 個，依 `udi` 由小到大，跟檔案順序無關，所以每次都一樣）。

| 代碼 | 規則 | 真實檔筆數 | 依據／說明 |
|---|---|---|---|
| `failure_without_mode`（①） | `machine_failure = 1`，但五種故障模式全為 0 | 9 | 「有故障但說不出原因」。D18 的對象，見 interview-notes M1-5 |
| `mode_without_failure`（②） | 任一故障模式為 1，但 `machine_failure = 0` | 18（全是 RNF） | 報告另列 `by_mode`：每種模式各幾列。AI4I 的 RNF 共 19 筆，其中 18 筆沒有標成故障 |
| `product_id_type_mismatch`（③） | `product_id` 第一個字元 ≠ `quality_type` | 0 | AI4I 的 Product ID 開頭字母就是品質等級。比對區分大小寫：`m14860` 配 `M` 也算不符（真實資料都是大寫，出現小寫代表來源格式變了） |
| `temp_diff_out_of_range`（④） | `process_temp_k − air_temp_k` 不在 **7.0～13.0 K**（含邊界） | 0 | 見下 |

**④ 溫差區間的依據**：AI4I 的製程溫度是「環境溫度 + 10 K，再加上標準差 1 K 的雜訊」產生的（`docs/ai4i-data-guide.html` 第 4 節、UCI 頁面說明），所以溫差應該落在 10 K 附近。取 **10 K ± 3σ（3 K）**：如果雜訊是常態分佈，落在外面的機率約千分之三，出現就值得看一眼。真實檔的溫差是 7.6～12.1 K（平均 10.00、標準差 1.00，跟產生方式一致），所以 0 筆。製程溫度比環境溫度低（溫差為負）也會落在區間外。

⚠️ **不要跟 HDF 混淆**：HDF（散熱故障）的條件是「溫差 < 8.6 K **而且** 轉速 < 1380 rpm」，那是資料刻意模擬的**真實故障**，模型要學的訊號；8.0 K 的溫差在這裡完全正常，不會被警告。④ 找的是「不像這個製程會產生的讀值」，例如感測器接反、單位錯、欄位對調。

**為什麼這些是警告而不是錯誤**：數值本身合法（型別對、範圍內），只是彼此之間「不太一致」。ETL 不知道哪一個欄位才是對的（是 `machine_failure` 標錯，還是故障模式漏標？），所以照原樣寫入、列進報告，要不要排除留給建模時決定（D7、D18）。
