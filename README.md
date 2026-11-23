# 製造現場 AI 助理（Manufacturing AI Assistant）

[![tests](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml/badge.svg)](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml)

以公開製造資料集（AI4I 2020）實作「資料管線 → 預測模型 → API／儀表板 → LLM 助理」的完整流程，情境設定在 PCB／電子製造現場。

> 開發中，目前進度：**M2 模型與服務**（基準模型訓練）。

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

> ⚠️ **已經建過資料庫的人**：`db/init/` 的建表 SQL 只在 volume 是空的時候執行。schema 有更新時（例如 ticket 04 在 `etl_runs` 新增了 `quality_report` 欄位），要重建 volume 才會生效：
>
> ```bash
> docker compose down -v && docker compose up -d
> ```
>
> `-v` 會**刪除所有資料**，之後要重跑 ETL（第 5 步）。測試資料庫則用 `python -m scripts.setup_test_db` 重建。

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
run 1: success | read 10000 | inserted 10000 | updated 0 | unchanged 0 | rejected 0
quality report (warnings only: these rows were loaded unchanged)
  failure_without_mode            9  udi 1438, 2750, 4045, 4685, 5537, ...
  mode_without_failure           18  udi 1222, 1303, 1749, 2073, 2560, ...
  product_id_type_mismatch        0
  temp_diff_out_of_range          0
failure rate by machine        udi<=5000  udi>5000       all
  machine  1                       5.15%     1.78%     3.43%
  machine  2                       4.68%     1.92%     3.26%
  machine  3 (drift, ADR-003)      4.28%     5.32%     4.80%
  machine  4                       4.70%     1.96%     3.28%
  machine  5                       3.55%     2.00%     2.80%
  machine  6                       5.09%     1.18%     3.13%
  machine  7                       4.13%     1.87%     3.01%
  machine  8                       4.95%     2.12%     3.59%
  machine  9                       5.66%     0.99%     3.34%
  machine 10                       4.83%     1.76%     3.30%
  total                            4.70%     2.08%     3.39%
quality report file: reports/quality/run_1.json
```

第一行是執行摘要，下面是**品質報告摘要**（每次成功執行都會印；下面其他範例只列第一行）：

- **警告**：照常寫入、不退回，只是列出來讓人知道。每類附筆數與前 5 個範例 UDI（JSON 檔裡有前 10 個）。規則與依據見 [`docs/schema.md` 第 8 節「警告級規則」](docs/schema.md#警告級規則品質報告)。
  - `failure_without_mode`：標了故障，但五種故障模式都是 0（AI4I 已知約 9 筆）。
  - `mode_without_failure`：有故障模式（實際全是 RNF 隨機故障），但沒標故障。
  - `product_id_type_mismatch`：Product ID 開頭字母跟 Type 不同。
  - `temp_diff_out_of_range`：製程溫度 − 環境溫度不在 7.0～13.0 K。
- **各機台故障率**：前段（UDI ≤ 5000）／後段（UDI > 5000）／全期。3 號機後段 5.32%，其他機台 0.99%～2.12%，這是**刻意模擬的情境**（見下方「關於模擬欄位」）。
- 完整報告存成 `reports/quality/run_<run_id>.json`（`reports/` 不進 git），同一份內容也寫進資料庫 `etl_runs.quality_report`。可以用 `--report-dir 其他資料夾` 改存放位置。範例：[`docs/sample-quality-report.json`](docs/sample-quality-report.json)。

同一份檔案再跑一次：檔案內容（SHA-256）跟上一次成功的執行相同，ETL **一列都不讀**，直接記為 `skipped`（增量）：

```
run 2: skipped | file unchanged since run 1 (use --force to reload)
```

加 `--force` 強制重跑：每一列都會重新讀取、比對，但逐筆指紋相同，所以全部是「未變動」，資料不會重複寫入（冪等）：

```bash
python -m etl.load data/raw/ai4i2020.csv --force
```

```
run 3: success | read 10000 | inserted 0 | updated 0 | unchanged 10000 | rejected 0
```

只改了其中一筆的檔案（例如 UDI 2 的扭力 46.3 改成 46.9），檔案指紋不同，會逐筆比對，結果是 `updated 1 | unchanged 9999`：只有那一筆被更新。

> 「跟上一次成功的執行相同」只看**最近一次** `success`：中間若載入過別的檔案，再載回舊檔就會照常處理。`skipped`、`failed` 的執行不算數。

確認資料筆數與各機台分佈：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -e "SELECT machine_id, COUNT(*) AS n, SUM(machine_failure) AS failures FROM sensor_readings GROUP BY machine_id;"'
```

#### 壞資料會被退回，其他資料照常寫入

每一列都會先驗證（規則與範圍見 [`docs/schema.md` 第 8 節](docs/schema.md#8-驗證規則)）。缺值、型別錯誤、非法的 Type、重複的 UDI、超出物理範圍的資料會被**退回**：連同 CSV 行號、原始內容與原因寫進 `etl_rejects`，其他列照常寫入。ETL 只擋不改，不會自動補值或修正。

試試看：複製一份 CSV 並改壞 5 筆——第 4 行扭力改成 `999`、第 11 行 Type 改成 `X`、第 21 行刪掉環境溫度、第 31 行製程溫度寫成攝氏 `35.5`，再在第 51 行後面多插入一列重複的 UDI 5（`data/raw/` 不進 git）：

```bash
sed -e '4s/,49.4,/,999,/' -e '11s/,M,/,X,/' -e '21s/,298.9,/,,/' -e '31s/,309.4,/,35.5,/' \
    -e '51a 5,L47184,L,298.2,308.7,1408,41.0,9,0,0,0,0,0,0\r' \
    data/raw/ai4i2020.csv > data/raw/ai4i2020_dirty.csv
python -m etl.load data/raw/ai4i2020_dirty.csv
```

在上面三次執行之後跑，實際輸出：

```
run 4: success | read 10001 | inserted 0 | updated 0 | unchanged 9996 | rejected 5
```

被退回的列不會寫入，資料庫裡原本那幾筆維持上一次的值，所以其餘 9,996 筆都是「未變動」。查看退回原因：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -t -e "SELECT line_no, reason, raw_line FROM etl_rejects WHERE run_id = 4;"'
```

```
+---------+--------------------------------------------------------------+-------------------------------------------------+
| line_no | reason                                                       | raw_line                                        |
+---------+--------------------------------------------------------------+-------------------------------------------------+
|       4 | Torque [Nm]: out of range 0.0 to 200.0: '999'                | 3,L47182,L,298.1,308.5,1498,999,5,0,0,0,0,0,0   |
|      11 | Type: must be L, M or H, got 'X'                             | 10,M14869,X,298.5,309,1741,28.0,21,0,0,0,0,0,0  |
|      21 | Air temperature [K]: missing value                           | 20,M14879,M,,309.3,1632,32.5,55,0,0,0,0,0,0     |
|      31 | Process temperature [K]: out of range 250.0 to 400.0: '35.5' | 30,L47209,L,299.0,35.5,1693,30.1,84,0,0,0,0,0,0 |
|      52 | UDI: duplicate of line 6                                     | 5,L47184,L,298.2,308.7,1408,41.0,9,0,0,0,0,0,0  |
+---------+--------------------------------------------------------------+-------------------------------------------------+
```

`line_no` 是 CSV 的行號（標頭是第 1 行），可以直接用編輯器跳到那一行對照。

#### 失敗時整批撤回

整個檔案在**一個交易**裡寫入：感測資料、退回紀錄和「這次執行成功」的標記一起確認，或一起撤回。中途發生任何錯誤（資料庫拒絕寫入、連線中斷、標頭缺欄……），這次執行寫過的資料列與退回列全部撤回，資料庫維持執行前的樣子；`etl_runs` 仍會留下一筆 `failed` 與錯誤原因（用另一條連線寫入），指令以非 0 結束。

例如標頭缺少必要欄位（欄名打錯）時：

```bash
sed '1s/UDI,/ID,/' data/raw/ai4i2020.csv > data/raw/ai4i2020_badheader.csv
python -m etl.load data/raw/ai4i2020_badheader.csv; echo "exit code: $?"
```

```
run 5: failed | line 1: missing column(s): UDI (nothing was written)
exit code: 1
```

用 SQL 查每次執行的品質報告（只有 `success` 有報告，`skipped`、`failed` 是 `NULL`）：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -t -e "SELECT run_id, status, JSON_EXTRACT(quality_report, \"\$.warnings.failure_without_mode.count\") AS no_mode, JSON_EXTRACT(quality_report, \"\$.warnings.mode_without_failure.by_mode.rnf\") AS rnf_only FROM etl_runs ORDER BY run_id;"'
```

```
+--------+---------+---------+----------+
| run_id | status  | no_mode | rnf_only |
+--------+---------+---------+----------+
|      1 | success | 9       | 18       |
|      2 | skipped | NULL    | NULL     |
|      3 | success | 9       | 18       |
|      4 | success | 9       | 18       |
|      5 | failed  | NULL    | NULL     |
+--------+---------+---------+----------+
```

查看每次執行的狀態：

```bash
docker compose exec mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -t -e "SELECT run_id, status, rows_read, rows_inserted, rows_updated, rows_unchanged, rows_rejected, error_message FROM etl_runs ORDER BY run_id;"'
```

```
+--------+---------+-----------+---------------+--------------+----------------+---------------+--------------------------------+
| run_id | status  | rows_read | rows_inserted | rows_updated | rows_unchanged | rows_rejected | error_message                  |
+--------+---------+-----------+---------------+--------------+----------------+---------------+--------------------------------+
|      1 | success |     10000 |         10000 |            0 |              0 |             0 | NULL                           |
|      2 | skipped |         0 |             0 |            0 |              0 |             0 | NULL                           |
|      3 | success |     10000 |             0 |            0 |          10000 |             0 | NULL                           |
|      4 | success |     10001 |             0 |            0 |           9996 |             5 | NULL                           |
|      5 | failed  |         0 |             0 |            0 |              0 |             0 | line 1: missing column(s): UDI |
+--------+---------+-----------+---------------+--------------+----------------+---------------+--------------------------------+
```

### 6. 訓練模型

ETL 載入資料後，在專案根目錄執行：

```bash
python -m ml.train
```

它會從 MySQL 讀取 `sensor_readings` 全部資料，依 `udi` 排序後以 seed 42 做 80／20 **分層切分**（開發集／最終測試集），在開發集上用分層 5 折交叉驗證比較「類別權重」與「不處理」兩種邏輯迴歸，最後用開發集全部資料重新訓練類別權重版本並存檔。**最終測試集在這一步完全不使用**（只記錄筆數），留給下一步選完模型與門檻後評估一次。

實際輸出（真實資料 10,000 筆）：

```
training data: factory.sensor_readings | 10000 rows | 339 failures | latest ETL run 4 | sha256 af5001c47339
D18-A: all rows kept (9 failures without a failure mode)
split (stratified, seed 42):
  dev set:  8000 rows (271 failures)
  test set: 2000 rows (68 failures), sealed: not evaluated (ticket 06)

5-fold stratified CV on the dev set, same folds for both variants (recall/precision/accuracy at threshold 0.5; ticket 06 picks the threshold)

class_weight=balanced
  fold   rows  fail   PR-AUC  ROC-AUC   recall  precision  accuracy  always normal
  1      1600    54   0.4249   0.9257   0.8704     0.1728    0.8550         0.9663
  2      1600    54   0.5876   0.9203   0.8519     0.1570    0.8406         0.9663
  3      1600    54   0.4501   0.9402   0.8889     0.1678    0.8475         0.9663
  4      1600    54   0.4294   0.9259   0.8519     0.1631    0.8475         0.9663
  5      1600    55   0.3865   0.9096   0.7636     0.1538    0.8475         0.9656
  mean                0.4557   0.9244   0.8453     0.1629    0.8476         0.9661
  std                 0.0691   0.0099   0.0431     0.0069    0.0045         0.0003

no weighting (control)
  fold   rows  fail   PR-AUC  ROC-AUC   recall  precision  accuracy  always normal
  1      1600    54   0.4537   0.9065   0.2593     0.7778    0.9725         0.9663
  2      1600    54   0.6224   0.9226   0.3333     0.9474    0.9769         0.9663
  3      1600    54   0.5037   0.9340   0.2222     0.7500    0.9712         0.9663
  4      1600    54   0.4756   0.9116   0.2407     0.7222    0.9712         0.9663
  5      1600    55   0.4472   0.9046   0.1636     0.6923    0.9688         0.9656
  mean                0.5005   0.9158   0.2438     0.7779    0.9721         0.9661
  std                 0.0640   0.0110   0.0551     0.0894    0.0027         0.0003

accuracy vs always normal: a model that never raises an alarm already gets the 'always normal' accuracy.

final model: class_weight_balanced, refit on all 8000 dev rows
model file:    models/baseline-logreg-20261123-163101.joblib
metadata file: models/baseline-logreg-20261123-163101.json
```

- **PR-AUC** 是選模型的主要指標（隨機亂猜約等於故障比例 0.034）；ROC-AUC 只當對照。recall／precision／accuracy 用 0.5 當門檻**只是暫定**，正式門檻由成本法決定（ticket 06）。
- **always normal** 是「永遠猜正常」的 accuracy（0.966）：類別權重模型的 accuracy（0.848）比它還低，卻抓到 85% 的故障——這就是為什麼不用 accuracy 評估。
- 每次執行都會產生新的版本名稱（`baseline-logreg-<日期>-<時間>`）；同一份資料重跑，數字完全相同。用 `--out-dir 其他資料夾` 可改存放位置。
- `models/` 不進 git：`.joblib` 是把「特徵計算 + 標準化 + 模型」綁在一起的 Pipeline，`.json` 是中繼資料（版本、特徵清單、切分、兩組 CV 結果、資料來源與指紋、scikit-learn 版本、`test_set_evaluated: false`）。升級 scikit-learn 後要重新訓練。
- 結果解讀與「為什麼不處理的 PR-AUC 反而較高、最終仍用類別權重」見 [`docs/experiments.md`](docs/experiments.md)。

載回模型，給**原始讀值**（欄位名稱同資料庫）就能拿到故障機率，衍生特徵由 Pipeline 自己算：

```bash
python -c "import glob, joblib, pandas as pd; p = joblib.load(sorted(glob.glob('models/*.joblib'))[-1]); print(p.predict_proba(pd.DataFrame([dict(quality_type='M', air_temp_k=298.1, process_temp_k=308.6, rotational_speed_rpm=1551, torque_nm=42.8, tool_wear_min=0), dict(quality_type='L', air_temp_k=298.9, process_temp_k=309.1, rotational_speed_rpm=1282, torque_nm=60.7, tool_wear_min=216)]))[:, 1].round(4))"
```

```
[0.0073 0.9695]
```

第一筆是 UDI 1 的讀值（正常），第二筆是自己編的「低轉速、高扭力、刀具磨耗 216 分鐘」讀值（過負荷）。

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
| [`docs/schema.md`](docs/schema.md) | 資料表設計、ER 圖、模擬欄位規則、冪等寫入、驗證與警告規則 |
| [`docs/sample-quality-report.json`](docs/sample-quality-report.json) | 真實檔第一次載入的完整品質報告（範例） |
| [`docs/experiments.md`](docs/experiments.md) | 模型實驗紀錄：設定、交叉驗證結果與解讀 |
| [`docs/interview-notes.md`](docs/interview-notes.md) | 各模組設計取捨與面試追問清單 |

## 資料來源與引用

本專案使用 AI4I 2020 Predictive Maintenance Dataset，以 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授權：

> AI4I 2020 Predictive Maintenance Dataset [Dataset]. (2020). UCI Machine Learning Repository. https://doi.org/10.24432/C5HS5C.

本專案新增了模擬的機台編號與時間欄位（見下節），未修改任何原始數值。詳見 [`docs/data-sources.md`](docs/data-sources.md)。

## 關於模擬欄位

AI4I 是合成資料，沒有機台編號與時間戳記。本專案的 `machine_id`、`reading_ts` 為**依固定規則產生的模擬欄位**，其中「3 號機後段故障率上升」是為了展示跨工具查詢而**刻意設計的情境**，規則見 [`docs/schema.md`](docs/schema.md) 第 4 節。感測數值與故障標記均未修改。
