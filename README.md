# 製造現場 AI 助理（Manufacturing AI Assistant）

[![tests](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml/badge.svg)](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml)

以公開製造資料集（AI4I 2020）實作「資料管線 → 預測模型 → API／儀表板 → LLM 助理」的完整流程，情境設定在 PCB／電子製造現場。

> 開發中，目前進度：**M3 MVP**（M2 的預測 API、漂移偵測、監控儀表板已完成；MCP server 與 `query_sql` 見第 12 步）。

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

打開 `.env`，把三個密碼（`MYSQL_ROOT_PASSWORD`、應用程式帳號 `MYSQL_PASSWORD`、MCP 唯讀帳號 `MYSQL_READONLY_PASSWORD`）改成自己的值。若本機已有 MySQL 佔用 3306，把 `MYSQL_PORT` 改成 3307。

### 3. 啟動 MySQL

```bash
docker compose up -d
```

第一次啟動會自動建立資料表與 MCP 用的唯讀帳號（`db/init/` 依檔名順序執行：`01_schema.sql`、`02_prediction_logs.sql`、`03_readonly_user.sh`）。確認狀態為 `healthy`：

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
python -c "import glob, joblib, pandas as pd; p = joblib.load(sorted(glob.glob('models/baseline-logreg-*.joblib'))[-1]); print(p.predict_proba(pd.DataFrame([dict(quality_type='M', air_temp_k=298.1, process_temp_k=308.6, rotational_speed_rpm=1551, torque_nm=42.8, tool_wear_min=0), dict(quality_type='L', air_temp_k=298.9, process_temp_k=309.1, rotational_speed_rpm=1282, torque_nm=60.7, tool_wear_min=216)]))[:, 1].round(4))"
```

```
[0.0073 0.9695]
```

第一筆是 UDI 1 的讀值（正常），第二筆是自己編的「低轉速、高扭力、刀具磨耗 216 分鐘」讀值（過負荷）。

### 7. 模型選擇與門檻

在開發集上比較三種模型、選出主力模型，並用「漏報：誤報 = 10：1」的成本找判定門檻：

```bash
python -m ml.select
```

它沿用上一步的切分與**同一組 5 折**（輸出第三行的折指紋與 `python -m ml.train` 中繼資料裡的相同），比較邏輯迴歸、隨機森林、HistGradientBoosting 各自「有／無類別權重」共 6 組的 PR-AUC；在有類別權重的候選中（ADR-007）選 PR-AUC 最高者為主力模型；用主力模型的 **out-of-fold 機率**（每一筆都由沒看過它的那一折模型打分）找出 5:1、10:1、20:1 三種成本比下成本最低的門檻；再把精確率下限法、只用原始欄位、SPC ±3σ 三個對照組放進同一張表。最後用開發集全部資料重訓主力模型並存檔。**最終測試集在這一步仍然封存。**

實際輸出（真實資料 10,000 筆，約 30 秒）：

```
training data: factory.sensor_readings | 10000 rows | 339 failures | latest ETL run 4 | sha256 af5001c47339
dev set: 8000 rows (271 failures) | test set: 2000 rows (68 failures)
folds: same 5 stratified folds as python -m ml.train; validation udi fingerprints b90e6bd2 94df7073 46710811 450ae65f beee8c66

5-fold CV PR-AUC on the dev set (higher is better; random guessing ~ 0.034)
  model                   weighting     fold 1  fold 2  fold 3  fold 4  fold 5     mean     std
  logistic_regression     balanced      0.4249  0.5876  0.4501  0.4294  0.3865   0.4557  0.0691
  logistic_regression     none          0.4537  0.6224  0.5037  0.4756  0.4472   0.5005  0.0640
  random_forest           balanced      0.8967  0.9077  0.9343  0.8657  0.8541   0.8917  0.0289
  random_forest           none          0.9158  0.9198  0.9203  0.8766  0.8536   0.8972  0.0272
  hist_gradient_boosting  balanced      0.9111  0.8959  0.9410  0.8656  0.8526   0.8932  0.0317  <- primary
  hist_gradient_boosting  none          0.8954  0.8874  0.9259  0.8801  0.8471   0.8872  0.0254
primary: hist_gradient_boosting, class_weight=balanced (highest mean PR-AUC among the class-weighted candidates, ADR-007)
best overall: random_forest, no_weighting (mean PR-AUC 0.8972)

threshold by expected cost (primary model, out-of-fold probabilities on the dev set, thresholds 0.01..0.99)
  FN:FP   threshold    TP    FP    FN     TN   recall  precision   cost  cost/reading
  5:1          0.69   224    13    47   7716   0.8266     0.9451    248        0.0310
  10:1         0.20   230    59    41   7670   0.8487     0.7958    469        0.0586  <- used
  20:1         0.05   236   151    35   7578   0.8708     0.6098    851        0.1064

threshold vs cost (every 0.05, plus each ratio's minimum; full table in the CSV below)
  threshold    TP    FP    FN   cost 5:1  cost 10:1  cost 20:1
       0.05   236   151    35        326        501        851  <- min 20:1
       0.10   231   107    40        307        507        907
       0.15   230    77    41        282        487        897
       0.20   230    59    41        264        469        879  <- min 10:1
       0.25   228    51    43        266        481        911
       0.30   227    46    44        266        486        926
       0.35   226    39    45        264        489        939
       0.40   226    33    45        258        483        933
       0.45   225    29    46        259        489        949
       0.50   225    23    46        253        483        943
       0.55   224    20    47        255        490        960
       0.60   224    18    47        253        488        958
       0.65   224    17    47        252        487        957
       0.69   224    13    47        248        483        953  <- min 5:1
       0.70   224    13    47        248        483        953
       0.75   223    10    48        250        490        970
       0.80   223     9    48        249        489        969
       0.85   222     8    49        253        498        988
       0.90   220     6    51        261        516       1026
       0.95   218     4    53        269        534       1064

comparison with the controls (out-of-fold on the dev set, cost at 10:1)
  method                              PR-AUC  threshold   recall  precision    FN    FP  cost 10:1
  primary, min cost 10:1 (hgb)        0.8932       0.20   0.8487     0.7958    41    59        469
  precision >= 0.5 (D13-B)            0.8932       0.02   0.8782     0.5118    33   227        557
  raw features only (D15-B)           0.7930       0.25   0.8376     0.5732    44   169        609
  SPC +-3 sigma (D16)                    N/A  +-3 sigma   0.1808     0.2768   222   128       2348

model file:    models/hgb-balanced-20261123-164819.joblib
metadata file: models/hgb-balanced-20261123-164819.json
current model: models/current.json
cost table:    reports/threshold-cost-hgb-balanced-20261123-164819.csv
test set: 2000 rows, sealed; evaluate once with python -m ml.select --evaluate-test
```

- **PR-AUC 表**選模型（跟門檻無關）；**門檻表**選切點（成本 = 10 × 漏報 + 1 × 誤報，單位是「一次誤報」）。兩件事分開做（D13、ADR-006）。
- `<- used` 是寫進中繼資料的門檻；5:1、20:1 是敏感度比較：漏報越貴，門檻越低、警報越多。
- `models/current.json` 指向目前的主力模型（預測 API 會讀它）；`models/<版本>.json` 中繼資料含門檻、成本比、三種成本比的門檻、6 組 CV 比較、對照組、特徵分佈基準（漂移偵測用）、資料來源、scikit-learn 版本。
- 完整的「門檻 vs 成本」表（0.01～0.99）存在 `reports/threshold-cost-<版本>.csv`（不進 git）。
- 同一份資料重跑，數字相同（固定 seed、同一組折）；版本名稱會不同，`current.json` 會指向新的版本。
- 結果解讀見 [`docs/experiments.md`](docs/experiments.md) EXP-02。

**最終測試集只評估一次**。選完模型和門檻後執行：

```bash
python -m ml.select --evaluate-test
```

實際輸出：

```
final-test set, evaluated once: hgb-balanced-20261123-164819 at 2026-11-23T16:48:56+00:00
  test set: 2000 rows (68 failures), never used for any choice
  PR-AUC: 0.9003   (CV mean on the dev set: 0.8932)
  threshold 0.20 (cost 10:1):
    TP 58  FP 19  FN 10  TN 1913
    recall 0.8529  precision 0.7532  cost 119  cost/reading 0.0595
  at the other cost ratios' thresholds:
    5:1    threshold 0.69: TP 57 FP 1 FN 11 TN 1931  recall 0.8382  precision 0.9828  cost 56
    10:1   threshold 0.20: TP 58 FP 19 FN 10 TN 1913  recall 0.8529  precision 0.7532  cost 119
    20:1   threshold 0.05: TP 61 FP 39 FN 7 TN 1893  recall 0.8971  precision 0.6100  cost 179
recorded in the model metadata and in test-set-ledger.json next to it; a second evaluation is refused
```

再執行一次會被拒絕（exit code 3），結果不會被覆寫：

```
refused: the test set was already evaluated for hgb-balanced-20261123-164819 at 2026-11-23T16:48:56+00:00 (PR-AUC 0.9003); it is used only once
```

- 結果寫進模型中繼資料（`test_set_evaluated: true`、`test_result`）和 `models/test-set-ledger.json`。帳本用「測試集的列」的指紋記錄，所以重新 `python -m ml.select` 產生新模型後，同一份測試集也不能再評估一次（會顯示 `these test rows were already evaluated`）。
- 資料庫的資料在選模型之後被改過時，評估會拒絕並要求重新選模型（測試集可能已經不同）。
- 這個保護是防「不小心」，不是防故意：刻意不提供 `--force`。真的要重來（例如換了資料），刪除 `models/test-set-ledger.json` 並在 `docs/experiments.md` 註明原因。
- 如果你在本機第一次執行，數字應與上面相同（在你的機器上這是第一次使用測試集）。

載回主力模型，給原始讀值，拿到機率，再用中繼資料的門檻判定：

```bash
python -c "import json, joblib, pandas as pd; c = json.load(open('models/current.json')); m = json.load(open('models/' + c['metadata_file'])); p = joblib.load('models/' + c['model_file']); X = pd.DataFrame([dict(quality_type='M', air_temp_k=298.1, process_temp_k=308.6, rotational_speed_rpm=1551, torque_nm=42.8, tool_wear_min=0), dict(quality_type='L', air_temp_k=298.9, process_temp_k=309.1, rotational_speed_rpm=1282, torque_nm=60.7, tool_wear_min=216), dict(quality_type='L', air_temp_k=302.5, process_temp_k=310.8, rotational_speed_rpm=1360, torque_nm=48.0, tool_wear_min=120)]); proba = p.predict_proba(X)[:, 1]; print(c['model_version'], '| threshold', m['threshold'], '| FN:FP =', str(m['cost_ratio']['fn']) + ':1'); [print(f'reading {i}: probability {v:.4f} -> alarm {int(v >= m[\"threshold\"])}') for i, v in enumerate(proba, 1)]"
```

```
hgb-balanced-20261123-164819 | threshold 0.2 | FN:FP = 10:1
reading 1: probability 0.0000 -> alarm 0
reading 2: probability 1.0000 -> alarm 1
reading 3: probability 0.9998 -> alarm 1
```

第 1 筆是 UDI 1 的讀值（正常）；第 2 筆是自己編的過負荷讀值（磨耗 216 分鐘 × 扭力 60.7）；第 3 筆是自己編的散熱不良讀值（溫差 8.3 K、轉速 1,360 rpm）。三筆都不是從測試集拿的。

### 8. 預測 API

把主力模型包成 HTTP 服務：送**原始讀值**（欄位名稱同 `sensor_readings`），回傳每一筆的故障機率、判定結果、模型版本與門檻。衍生特徵由模型 Pipeline 自己計算；API 預測時**不查資料庫**（D20），只讀 `models/current.json` 指向的模型。每次預測在回應送出後寫進 MySQL 的 `prediction_logs`，用來偵測漂移（第 9 步）；資料庫掛掉時預測照常回傳。

| 端點 | 說明 |
|---|---|
| `POST /predict` | 請求本文 `{"readings": [讀值, ...]}`，1～1,000 筆（`PREDICT_MAX_BATCH`）。單筆就是長度 1 的清單 |
| `GET /health` | 有模型：200 與模型版本；沒有可用的模型：503 與原因 |
| `GET /metrics` | 漂移指標：最近 500 筆預測與訓練資料的 PSI（第 9 步） |
| `GET /docs` | 自動產生的互動式文件（Swagger UI），可以直接在瀏覽器試打 |

每筆讀值必須剛好是這 6 個欄位：

| 欄位 | 型別 | 允許範圍（同 ETL，見 `docs/schema.md` 第 8 節） |
|---|---|---|
| `quality_type` | 字串 | `L`、`M`、`H`（大寫） |
| `air_temp_k` | 數字 | 250.0～350.0 |
| `process_temp_k` | 數字 | 250.0～400.0 |
| `rotational_speed_rpm` | 整數 | 0～10,000 |
| `torque_nm` | 數字 | 0.0～200.0 |
| `tool_wear_min` | 整數 | 0～1,000 |

- 多送欄位（例如 `machine_failure`，或把 `torque_nm` 拼成 `torque`）會被拒絕，不會默默忽略。
- 數字要是 JSON 數字：`"42.8"`（字串）、`true` 會被拒絕；整數欄位不接受 `1551.5`。
- 判定規則：`failure_probability >= threshold` 時 `failure_predicted` 為 `true`。門檻來自模型中繼資料（成本法 10:1，第 7 步），不是 0.5。機率**不四捨五入**，所以任何人都能自己驗算判定。
- 回應的 `request_id` 是這次呼叫的 UUID，每次都不同；這一批讀值在 `prediction_logs` 裡就記在這個 `request_id` 底下。

#### 方法一：本機直接啟動

需要先完成第 7 步（`models/current.json` 存在）。在專案根目錄、已啟用虛擬環境：

```bash
uvicorn api.main:app --port 8000
```

```
INFO:     Started server process [4428]
INFO:     Waiting for application startup.
INFO:     model hgb-balanced-20261123-164819 loaded from models (threshold 0.2)
INFO:     predictions are logged to 127.0.0.1:3306/factory prediction_logs
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

開另一個終端機呼叫（下面的 curl 範例兩種啟動方式都適用）。按 `Ctrl+C` 停止。兩種方式都用 8000 埠，請擇一，不要同時開。

#### 方法二：用 docker compose 啟動

```bash
docker compose --profile api up -d --build
```

第一次會建置映像（約 1 分鐘）。MySQL 照常啟動；API 容器不依賴 MySQL（MySQL 沒起來 API 也能預測，只是不寫紀錄）。API 容器用 `.env` 的帳密、以服務名稱 `mysql` 連資料庫寫預測紀錄。確認兩個服務都是 `healthy`：

```bash
docker compose --profile api ps
```

```
NAME            IMAGE       COMMAND                  SERVICE   CREATED              STATUS                        PORTS
wt-07-api-1     wt-07-api   "uvicorn api.main:ap…"   api       About a minute ago   Up About a minute (healthy)   0.0.0.0:8000->8000/tcp
wt-07-mysql-1   mysql:8.4   "docker-entrypoint.s…"   mysql     2 minutes ago        Up 2 minutes (healthy)        0.0.0.0:3306->3306/tcp, 33060/tcp
```

（名稱的前綴是專案資料夾名稱，上面是驗證用的資料夾 `wt-07`，你的會是 `manufacturing-ai-assistant-sidep`。）

- 模型目錄 `./models` 以**唯讀**方式掛進容器（`/app/models`），模型不會打包進映像，也不進 git。重新執行 `python -m ml.select` 後，只要 `docker compose --profile api restart api` 就會換成新模型，不用重建映像。
- 埠號用 `.env` 的 `API_PORT` 改（預設 8000）。
- 停止：`docker compose --profile api down`（不加 `-v`，MySQL 資料保留）。

#### 呼叫範例（實際回應）

健康檢查：

```bash
curl -s -w '\nHTTP %{http_code}\n' http://127.0.0.1:8000/health
```

```
{"status":"ok","model_loaded":true,"model_version":"hgb-balanced-20261123-164819","threshold":0.2,"reason":null}
HTTP 200
```

單筆（UDI 1 的讀值）：

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' -d '{"readings": [{"quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0}]}'
```

```
{"request_id":"505edcd6-7f4b-47f7-a1ca-e4e12c74ccb0","model_version":"hgb-balanced-20261123-164819","threshold":0.2,"predictions":[{"failure_probability":0.00003185491677246895,"failure_predicted":false}]}
HTTP 200
```

批次（第 7 步的三筆：正常、自編的過負荷、自編的散熱不良），回應順序與請求相同：

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' -d '{"readings": [{"quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0}, {"quality_type": "L", "air_temp_k": 298.9, "process_temp_k": 309.1, "rotational_speed_rpm": 1282, "torque_nm": 60.7, "tool_wear_min": 216}, {"quality_type": "L", "air_temp_k": 302.5, "process_temp_k": 310.8, "rotational_speed_rpm": 1360, "torque_nm": 48.0, "tool_wear_min": 120}]}'
```

```
{"request_id":"192ecef8-5d1e-46aa-803b-8ce2e2d1cc15","model_version":"hgb-balanced-20261123-164819","threshold":0.2,"predictions":[{"failure_probability":0.00003185491677246895,"failure_predicted":false},{"failure_probability":0.9999696161412456,"failure_predicted":true},{"failure_probability":0.9997506483517528,"failure_predicted":true}]}
HTTP 200
```

在你的機器上，`model_version` 是你自己執行 `python -m ml.select` 時的版本名稱；同一份資料、同一組套件版本，機率應相同（最多差在很後面的小數位），判定相同。`request_id` 每次都不同。

格式錯誤：回 **422**，`loc` 指出是第幾筆（從 0 算）、哪個欄位，同一次列出所有錯誤：

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' -d '{"readings": [{"quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0}, {"quality_type": "X", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 999, "tool_wear_min": 0}]}'
```

```
{"detail":[{"type":"literal_error","loc":["body","readings",1,"quality_type"],"msg":"Input should be 'L', 'M' or 'H'","input":"X","ctx":{"expected":"'L', 'M' or 'H'"}},{"type":"less_than_equal","loc":["body","readings",1,"torque_nm"],"msg":"Input should be less than or equal to 200","input":999,"ctx":{"le":200.0}}]}
HTTP 422
```

超過批次上限（1,001 筆）：同樣回 **422**，說明上限與實際筆數（不會把整批讀值原樣回傳）：

```bash
python3 -c "import json; r = dict(quality_type='M', air_temp_k=298.1, process_temp_k=308.6, rotational_speed_rpm=1551, torque_nm=42.8, tool_wear_min=0); print(json.dumps({'readings': [r] * 1001}))" | curl -s -w '\nHTTP %{http_code}\n' -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' -d @-
```

```
{"detail":[{"type":"too_long","loc":["body","readings"],"msg":"List should have at most 1000 items after validation, not 1001","ctx":{"field_type":"List","max_length":1000,"actual_length":1001}}]}
HTTP 422
```

#### 沒有模型時

服務照常啟動，不會崩潰；`/health`、`/predict`、`/metrics` 都回 **503** 並說明原因。之後只要模型出現（執行 `python -m ml.select`），下一個請求就會自動載入，不用重啟。用一個不存在的模型目錄、另開 8001 埠示範：

```bash
docker compose --profile api run -d --rm --name api-no-model -p 8001:8000 -e MODEL_DIR=no-model api
```

```bash
curl -s -w '\nHTTP %{http_code}\n' http://127.0.0.1:8001/health
```

```
{"status":"unavailable","model_loaded":false,"model_version":null,"threshold":null,"reason":"no-model/current.json not found; select a model with python -m ml.select"}
HTTP 503
```

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST http://127.0.0.1:8001/predict -H 'Content-Type: application/json' -d '{"readings": [{"quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0}]}'
```

```
{"detail":"model not available: no-model/current.json not found; select a model with python -m ml.select"}
HTTP 503
```

```bash
docker stop api-no-model
```

- 容器的健康檢查打 `/health`，沒有模型時 `docker ps` 先顯示 `health: starting`，約 1.5 分鐘後變成 `unhealthy`（雲端實測 91 秒）。
- 其他會回 503 的情況（原因都寫在回應裡）：`current.json` 指到的檔案不存在或壞掉、中繼資料沒有門檻、模型是用**不同版本的 scikit-learn** 存的（ADR-008，換套件版本後要重新 `python -m ml.select`）、模型需要的輸入欄位跟 API 不同。
- 本機方法一也一樣：`MODEL_DIR=no-model uvicorn api.main:app --port 8001`。

### 9. 預測紀錄與漂移偵測

模型上線後，現場送進來的資料可能慢慢變了（環境溫度變高、刀具換得晚）。模型不會報錯，但它是用「舊世界」的資料學的。這一步讓 API 把每次預測記下來，並用 **PSI**（Population Stability Index）比較「最近的輸入」和「訓練資料」的分佈（D21）。

- **預測紀錄**：每次 `POST /predict` 成功，每一筆讀值寫一列 `prediction_logs`（模型版本、6 個原始讀值、機率、門檻、判定、時間、`request_id`）。在回應送出**之後**才寫，不拖慢回應；資料庫掛掉時預測照常回傳，API 日誌多一行 `WARNING:  prediction log not written (...)`。欄位設計見 `docs/schema.md` 第 3 節。
- **`GET /metrics`**：取目前模型版本最近 500 筆紀錄（`DRIFT_WINDOW`），用模型 Pipeline 的特徵步驟算出模型實際看到的 11 個特徵，加上預測機率，各自跟模型中繼資料裡的訓練分佈（開發集 10 分位切點）比 PSI。不到 200 筆（`DRIFT_MIN_SAMPLES`）回報 `insufficient_data`，不給不可靠的數字。資料庫連不上時 `/metrics` 回 503，`/predict` 不受影響。

| PSI | 等級 | 意思 |
|---|---|---|
| < 0.1 | `stable`（穩定） | 分佈跟訓練時差不多 |
| 0.1～0.25 | `watch`（注意） | 有明顯變化，值得看一下是哪個特徵、為什麼 |
| > 0.25 | `alert`（警示） | 分佈已經跟訓練時很不一樣，模型的判斷可能不可靠，考慮查原因或重新訓練 |

門檻是信用評分模型監控常用的經驗值，不是統計檢定；PSI 只看「每個特徵自己的分佈」，看不到「讀值和故障之間的關係」變了（概念漂移）。觀念與限制見 `docs/interview-notes.md` M2-4。

#### 套用新的資料表（不清資料）

`prediction_logs` 放在新檔 `db/init/02_prediction_logs.sql`（`CREATE TABLE IF NOT EXISTS`）。全新的資料庫會在第一次啟動時自動建立；**已經有資料的資料庫**，用應用程式帳號手動套用一次，原有資料不受影響（重複執行也沒關係）：

```bash
docker compose exec -T mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' < db/init/02_prediction_logs.sql
```

```
mysql: [Warning] Using a password on the command line interface can be insecure.
```

（這行警告是 mysql 用戶端的固定提醒，沒有其他輸出就是成功。）測試資料庫也要重建一次，讓它有新表：`python -m scripts.setup_test_db`（輸出 `Test database `factory_test` is ready (schema: 01_schema.sql, 02_prediction_logs.sql).`）。

如果 API 已經在跑，套用後不用重啟：每次寫入都開新連線，下一個請求就會寫進新表。

#### `/metrics` 的回應

剛啟動、還沒有紀錄時：

```bash
curl -s http://127.0.0.1:8000/metrics
```

```
{"model_version":"hgb-balanced-20261123-164819","window_size":500,"min_samples":200,"samples":0,"overall_level":"insufficient_data","thresholds":{"watch_from":0.1,"alert_above":0.25},"items":[{"name":"air_temp_k","kind":"feature","psi":null,"level":"insufficient_data","samples":0}, ...（共 12 項）]}
```

| 欄位 | 說明 |
|---|---|
| `model_version` | 只比較這個版本（目前服務中的模型）的紀錄 |
| `window_size`、`min_samples` | 取最近幾筆、至少要幾筆才算 PSI |
| `samples` | 實際取到的筆數（最多 `window_size`） |
| `overall_level` | 所有有算出 PSI 的項目中最嚴重的等級 |
| `items` | 11 個特徵（`kind: feature`，名稱同模型的特徵）＋ `failure_probability`（`kind: prediction`），各自的 `psi`、`level`、`samples`。沒有 PSI 時 `psi` 是 `null`，`level` 說明原因：`insufficient_data`（筆數不足）或 `no_baseline`（舊模型的中繼資料沒有這一項的基準） |

PSI **不四捨五入**（跟機率一樣，避免 0.0999 顯示成 0.1 卻標成 stable）。跑完下面的示範腳本之後（格式化顯示前幾項）：

```bash
curl -s http://127.0.0.1:8000/metrics | python3 -m json.tool | head -24
```

```
{
    "model_version": "hgb-balanced-20261123-164819",
    "window_size": 500,
    "min_samples": 200,
    "samples": 500,
    "overall_level": "alert",
    "thresholds": {
        "watch_from": 0.1,
        "alert_above": 0.25
    },
    "items": [
        {
            "name": "air_temp_k",
            "kind": "feature",
            "psi": 5.83352473005225,
            "level": "alert",
            "samples": 500
        },
        {
            "name": "process_temp_k",
            "kind": "feature",
            "psi": 7.933604093043286,
            "level": "alert",
            "samples": 500
```

#### 示範：PSI 從穩定變成警示

需要 API 在跑（第 8 步任一方法）、正式庫有資料（第 5 步）。腳本在本機執行，用 `.env` 的帳密從 MySQL 讀樣本：

```bash
python -m scripts.drift_demo
```

它做兩件事：
1. 從 `sensor_readings` 隨機取 500 筆**真實讀值**（`ORDER BY RAND(42)`，每次一樣）送 `/predict`，印出 `/metrics`：應該全部 `stable`。
2. 另取 500 筆（種子 43），模擬工廠的變化：**環境溫度 +5 K**（製程溫度跟著 +5 K）、**刀具晚換、磨耗 +100 分鐘**，送 `/predict`，再印出 `/metrics`：被改的特徵變成 `alert`。

每一步送的筆數＝API 的 `window_size`，所以第二次的 `/metrics` 看到的全是偏移後的資料。紀錄是回應後才寫入，腳本會用回應的 `request_id` 在 `prediction_logs` 確認整批寫進去了，才查 `/metrics`。實際輸出：

```
API http://127.0.0.1:8000  model hgb-balanced-20261123-164819  window: latest 500 predictions (PSI needs at least 200)

[1/2] 500 real readings from sensor_readings (random sample, seed 42)
POST /predict: 500 predictions, 16 alarms (threshold 0.2), request_id b31ad43c-48e4-4789-bff7-efe1e735def3
GET /metrics: 500 logged predictions of hgb-balanced-20261123-164819
  item                        PSI  level
  air_temp_k               0.0145  stable 穩定
  process_temp_k           0.0233  stable 穩定
  rotational_speed_rpm     0.0196  stable 穩定
  torque_nm                0.0102  stable 穩定
  tool_wear_min            0.0421  stable 穩定
  temp_diff_k              0.0180  stable 穩定
  power_w                  0.0090  stable 穩定
  strain_min_nm            0.0283  stable 穩定
  quality_type_L           0.0003  stable 穩定
  quality_type_M           0.0016  stable 穩定
  quality_type_H           0.0013  stable 穩定
  failure_probability      0.0698  stable 穩定
  overall: stable 穩定

[2/2] 500 more real readings (seed 43), shifted: air and process temperature +5 K, tool wear +100 min
POST /predict: 500 predictions, 230 alarms (threshold 0.2), request_id 1d6aecc0-2212-48b5-a4af-36494c931b27
GET /metrics: 500 logged predictions of hgb-balanced-20261123-164819
  item                        PSI  level
  air_temp_k               5.8335  alert 警示
  process_temp_k           7.9336  alert 警示
  rotational_speed_rpm     0.0137  stable 穩定
  torque_nm                0.0151  stable 穩定
  tool_wear_min            3.6055  alert 警示
  temp_diff_k              0.0098  stable 穩定
  power_w                  0.0329  stable 穩定
  strain_min_nm            2.5447  alert 警示
  quality_type_L           0.0001  stable 穩定
  quality_type_M           0.0015  stable 穩定
  quality_type_H           0.0047  stable 穩定
  failure_probability      2.7582  alert 警示
  overall: alert 警示
```

怎麼讀這個結果：
- **被改的 3 個欄位**（兩個溫度、刀具磨耗）和用到磨耗的衍生特徵 `strain_min_nm`（磨耗 × 扭力）都是警示；轉速、扭力、功率、品質等級沒動，仍然穩定。
- **溫差 `temp_diff_k` 穩定**：兩個溫度一起升 5 K，相減後不變。PSI 一次只看一個特徵，這正是它看得到「整體變熱」、看得到「溫差變了」，但要你自己對照兩者才知道發生了什麼。
- **預測機率也是警示**：警報從 500 筆裡 16 次變成 230 次。輸入偏移已經實際改變了模型的輸出；這時要先查現場（感測器、換刀紀錄）再決定要不要重新訓練。
- 第一步的機率 PSI（0.07）比特徵高：基準是開發集的 **out-of-fold** 機率（模擬「沒看過的新資料」），而示範用的讀值大多是模型**訓練時看過**的（開發集佔 80%），模型對看過的資料比較有把握，機率分佈稍微不同。換一組樣本（`--seed`）偶爾會到 0.1 出頭的 `watch`。真正上線的新資料沒有這個效應。
- 選項：`--api http://127.0.0.1:8001`（API 位址）、`--seed`、`--air-temp-shift`、`--tool-wear-shift`。

#### 用 SQL 查預測紀錄

```bash
docker compose exec mysql sh -c 'mysql -t -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -e "SELECT request_id, COUNT(*) AS readings, ROUND(AVG(air_temp_k), 1) AS avg_air_temp_k, ROUND(AVG(tool_wear_min)) AS avg_tool_wear_min, SUM(failure_predicted) AS alarms, MIN(predicted_at) AS predicted_at FROM prediction_logs GROUP BY request_id ORDER BY MIN(log_id)"'
```

```
+--------------------------------------+----------+----------------+-------------------+--------+-------------------------+
| request_id                           | readings | avg_air_temp_k | avg_tool_wear_min | alarms | predicted_at            |
+--------------------------------------+----------+----------------+-------------------+--------+-------------------------+
| b31ad43c-48e4-4789-bff7-efe1e735def3 |      500 |          300.1 |               116 |     16 | 2026-11-25 22:29:29.016 |
| 1d6aecc0-2212-48b5-a4af-36494c931b27 |      500 |            305 |               207 |    230 | 2026-11-25 22:29:29.269 |
+--------------------------------------+----------+----------------+-------------------+--------+-------------------------+
```

（上面另有一行 mysql 的密碼警告。你的 `request_id`、時間不同；如果之前用 curl 打過 `/predict`，那些請求也會列出來。）

#### 資料庫停掉時

```bash
docker compose stop mysql
curl -s -w '
HTTP %{http_code}
' -X POST http://127.0.0.1:8000/predict -H 'Content-Type: application/json' -d '{"readings": [{"quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6, "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0}]}'
curl -s -w '
HTTP %{http_code}
' http://127.0.0.1:8000/metrics
docker compose --profile api logs api | grep 'prediction log not written'
```

```
{"request_id":"505edcd6-7f4b-47f7-a1ca-e4e12c74ccb0","model_version":"hgb-balanced-20261123-164819","threshold":0.2,"predictions":[{"failure_probability":0.00003185491677246895,"failure_predicted":false}]}
HTTP 200
{"detail":"prediction log not available: cannot read prediction_logs: OperationalError: (2003, \"Can't connect to MySQL server on 'mysql' ([Errno -2] Name or service not known)\")"}
HTTP 503
api-1  | WARNING:  prediction log not written (1 reading(s) of request 505edcd6-7f4b-47f7-a1ca-e4e12c74ccb0): OperationalError: (2003, "Can't connect to MySQL server on 'mysql' ([Errno -2] Name or service not known)")
```

預測照常回傳（`/health` 也仍是 200）；這一筆沒有被記錄。恢復：

```bash
docker compose start mysql
```

等 MySQL 變回 `healthy`（約 10 秒，`docker compose ps`），`/metrics` 就恢復 200，不用重啟 API。

### 10. 監控儀表板

用 Streamlit 把前面幾步串成一頁：現場人員打開網頁，由上到下看到**機台狀態 → 故障率趨勢 → SPC 管制圖與功率 Cpk → 漂移指標**（D22 規定的順序）。

![監控儀表板（API 與資料庫都正常）](.scratch/tickets/evidence/09-dashboard-full.png)

| 區塊 | 資料來源 | 看什麼 |
|---|---|---|
| 1. 機台狀態 | MySQL 取每台機台**最新一筆讀值** → **一次批次**呼叫 `POST /predict` | 10 台機台的最新讀值、故障機率、判定（機率 ≥ 門檻標成「警報」並以紅底顯示）、模型版本、門檻、分數計算時間。風險分數快取 `DASHBOARD_RISK_TTL_S` 秒（預設 300） |
| 2. 故障率趨勢 | MySQL（`sensor_readings`），每天、每台機台 | 藍線 3 號機、黑色虛線「其他 9 台合計」（故障數 ÷ 讀值數，不是各台故障率的平均）、灰色細線其他各機台；下方是最後一天 3 號機 vs 其他機台 |
| 3. SPC 管制圖與功率 Cpk | MySQL，功率 W = 扭力 × 轉速 × 2π／60（與模型特徵同一個函式 `ml.features.power_w`） | 每一筆讀值的功率、中心線、±3σ 管制界限（紅色虛線）、規格界限 3,500／9,000 W（黃色點線）、超出管制界限的點（紅點）；基準期與監控期的 Cp、Cpk 與判讀。可選機台（預設 3 號機，或全部機台） |
| 4. 漂移指標 | `GET /metrics`（第 9 步） | 整體等級、比較的筆數、12 項的 PSI 與等級（注意黃底、警示紅底）；樣本不足時顯示「樣本不足：目前只有 N 筆」 |

頁面上的模擬情境要明講：**機台編號與時間軸是模擬的，3 號機後段故障變多是刻意設計的展示情境（ADR-003）**，頁首與趨勢圖下方都有註明。

#### 啟動方式一：用 docker compose（建議）

需要 `models/current.json`（第 7 步）、正式庫有資料（第 5 步）：

```bash
docker compose --profile dashboard up -d --build
```

`dashboard` profile 會一起帶起 MySQL、**預測 API** 和儀表板（API 同時屬於 `api` 與 `dashboard` 兩個 profile，因為儀表板一半的內容來自它）。第一次會建置儀表板映像（約 1～2 分鐘）。確認三個服務都是 `healthy`：

```bash
docker compose --profile dashboard ps
```

```
NAME                IMAGE             COMMAND                  SERVICE     CREATED          STATUS                    PORTS
wt-09-api-1         wt-09-api         "uvicorn api.main:ap…"   api         35 seconds ago   Up 34 seconds (healthy)   0.0.0.0:8000->8000/tcp
wt-09-dashboard-1   wt-09-dashboard   "streamlit run dashb…"   dashboard   35 seconds ago   Up 33 seconds (healthy)   0.0.0.0:8501->8501/tcp
wt-09-mysql-1       mysql:8.4         "docker-entrypoint.s…"   mysql       35 seconds ago   Up 34 seconds (healthy)   0.0.0.0:3306->3306/tcp, 33060/tcp
```

（前綴是專案資料夾名稱，上面是驗證用的 `wt-09`。）用瀏覽器打開 **http://localhost:8501**（WSL2 的埠會自動轉到 Windows，直接在 Windows 的瀏覽器開即可）。

- 容器內 `API_URL=http://api:8000`、`MYSQL_HOST=mysql`（compose 網路的服務名稱），帳密從 `.env` 帶入。
- 埠號用 `.env` 的 `DASHBOARD_PORT` 改（預設 8501）；快取秒數用 `DASHBOARD_RISK_TTL_S`。
- 停止：`docker compose --profile dashboard down`（不加 `-v`，MySQL 資料保留）。

#### 啟動方式二：本機直接執行

API 要先在跑（第 8 步任一方法）。在專案根目錄、已啟用虛擬環境：

```bash
streamlit run dashboard/app.py
```

```
  You can now view your Streamlit app in your browser.

  Local URL: http://localhost:8501
  Network URL: http://192.0.2.2:8501
```

（`Network URL` 依你的機器而定；有些環境還會多一行 `External URL` 或 IPv6 的提示，可以忽略。）打開 http://localhost:8501。

設定從 `.env` 讀：`MYSQL_*`（同 ETL）、`API_URL`（預設 `http://127.0.0.1:8000`）、`DASHBOARD_RISK_TTL_S`（預設 300）。`.streamlit/config.toml` 關掉了使用統計回傳與自動開瀏覽器。按 `Ctrl+C` 停止。兩種方式都用 8501 埠，請擇一。

#### 各區塊的數字（真實資料）

- **機台狀態**：最新讀值都在 2026-10-07 22:09～22:39；目前模型下 10 台都是「正常」（0 / 10），機率最高的是 8 號機（刀具磨耗 210 分鐘，約 2.07%）、1 號機（約 0.27%），門檻 0.2。
- **故障率趨勢**：最後一天（10-07）**3 號機 7.80%**（11／141），其他 9 台合計 **1.15%**（14／1,219），差 +6.65 個百分點；第 1～4 天 3 號機跟其他機台沒有差別。第 3～4 天全廠一起升高是 AI4I 原始資料的分佈（跟模擬無關），AI4I 本身後段故障也比較少，所以要看「同一天跨機台比較」，而不是 3 號機自己的前後變化（`docs/schema.md` 第 4 節）。
- **SPC（3 號機）**：管制界限用 3 號機**前 3 天（10-01～10-03，基準期）427 筆**估計：中心線 **6,231.8 W**、σ 1,039.3 W、**LCL 3,114.0 W、UCL 9,349.6 W**；超出管制界限的點：基準期 2／427、監控期（10-04 起）4／553。
- **功率 Cpk（3 號機）**：基準期 **Cp 0.882、Cpk 0.876**；監控期 μ 6,364.2 W、σ 1,154.9 W，**Cp 0.794、Cpk 0.761**；兩段都是「不足（< 1.0）」，監控期更差（規格外的讀值 3 → 9 筆）。選「全部機台」：管制界限 3,087.5～9,462.7 W，Cpk 基準期 0.855、監控期 0.845。
- **怎麼讀**：管制界限（3,114～9,350 W）比規格界限（3,500～9,000 W）**還寬**，代表製程「正常的晃動」就會做出規格外的東西——這就是 Cpk < 1 的意思，也是 AI4I 有功率故障（PWF）的原因。落在 9,000～9,350 W 之間的點「在管制內、但不合規格」，管制圖不會叫，規格界限會。觀念見 `docs/interview-notes.md` M2-5。
- **漂移指標**：顯示 `/metrics` 的結果。剛跑完第 9 步的示範腳本時，最近 500 筆是偏移過的資料，所以整體是「警示」（兩個溫度、刀具磨耗、磨耗 × 扭力、預測機率）；從沒送過預測時顯示「樣本不足」。

#### 儀表板也會寫預測紀錄

儀表板呼叫 `/predict` 跟任何呼叫端一樣，**這 10 筆讀值會寫進 `prediction_logs`**，也會算進 `/metrics` 的 500 筆視窗。我們選擇**不改 API**（不加「來源」欄位），把它當成正常流量，理由：
- 它們是 `sensor_readings` 裡的**真實讀值**，送給模型的方式和其他呼叫端一樣；真正的工廠裡「每台機台最新的讀值」每分鐘都在變，這正是 `/metrics` 該監控的輸入。
- 一次只有 10 筆，而且有快取：同一組讀值在 `DASHBOARD_RISK_TTL_S`（300 秒）內不會重算，頁面也不會自己重新整理，只有有人打開或操作頁面時才可能重算。

要知道的副作用（雲端實測）：
- 第 9 步示範後（500 筆都是偏移資料）打開儀表板一次，視窗變成 490 筆偏移 + 10 筆真實讀值，`air_temp_k` 的 PSI 從 5.83 變成 5.00（仍是警示）。
- 這份資料是靜態的，最新讀值永遠是同 10 筆。如果長時間開著並反覆重新整理（每 5 分鐘一次、約 4 小時、50 次），視窗會被同樣 10 筆讀值填滿，PSI 會出現假的「警示」。展示時要注意；真正的產線不會有這個問題。
- 要區分來源，作法是 API 接受一個選填的來源標記（例如標頭 `X-Client`）並記進 `prediction_logs`、`/metrics` 只算現場流量；這會改到 08 的 API 與資料表，目前不做（見 interview-notes M2-5 延伸）。

#### 降級：API 或資料庫停掉時

每個區塊各自取資料，取不到時只有**那個區塊**顯示黃色提示與原因，其他區塊照常顯示，整頁不會出錯。停掉 API：

```bash
docker compose --profile dashboard stop api
```

重新整理頁面（按頁面上的「重新整理（清除快取）」：風險分數有快取，不清除的話 5 分鐘內仍會顯示停掉前算好的分數與當時的計算時間）：

![API 停掉時：機台狀態只剩讀值、漂移指標顯示原因，趨勢與 SPC 照常](.scratch/tickets/evidence/09-dashboard-api-down.png)

- **機台狀態**：「預測 API 無法提供風險分數，下表只有最新讀值」，原因 `cannot reach the prediction API at http://api:8000: ConnectError: [Errno -2] Name or service not known`；表格仍列出 10 台的最新讀值與功率。
- **漂移指標**：「漂移指標無法取得」，同樣的原因。
- **故障率趨勢、SPC**：照常（只需要資料庫）。

恢復：

```bash
docker compose --profile dashboard start api
```

等 API 變回 `healthy`（約 10 秒），重新整理頁面即恢復，不用重啟儀表板：取不到的結果**不會被快取**。

停掉資料庫（`docker compose --profile dashboard stop mysql`）時則相反：前三個區塊顯示「資料庫無法使用」與原因；漂移指標顯示 API 回的 503（`prediction log not available: ...`），因為 `/metrics` 也要讀資料庫。`docker compose --profile dashboard start mysql` 後恢復。

![資料庫停掉時](.scratch/tickets/evidence/09-dashboard-db-down.png)

### 11. 用容器執行 ETL 與訓練（選用）

不想在本機裝 Python 套件時，ETL、`ml.train`、`ml.select` 都可以在容器裡跑（D12）。容器透過 compose 網路連 MySQL：位址是服務名稱 `mysql`、埠 3306（compose 會覆寫 `.env` 裡給本機用的 `127.0.0.1` 與 `MYSQL_PORT`），帳密從 `.env` 帶入，**不帶 root 密碼**。`data/raw` 唯讀掛載，`models/`、`reports/` 可寫。

第一次先建立要寫入的資料夾（不然 Docker 會用 root 建立，容器內的使用者寫不進去）：

```bash
mkdir -p models reports
```

執行 ETL（預設指令就是 `python -m etl.load data/raw/ai4i2020.csv`，執行完容器自動刪除）：

```bash
docker compose --profile etl run --rm etl
```

資料庫是空的時候，輸出與第 5 步相同（`run 1: success | read 10000 | inserted 10000 | ...`，接著是品質報告）。資料已經載入過時：

```
run 2: skipped | file unchanged since run 1 (use --force to reload)
```

（run 編號依你的 `etl_runs` 而定。）其他指令接在服務名稱後面：

```bash
docker compose --profile etl run --rm etl python -m etl.load data/raw/ai4i2020.csv --force
```

```bash
docker compose --profile etl run --rm etl python -m ml.select
```

`ml.select` 在容器裡跑出的數字與第 7 步相同（PR-AUC 0.8932、門檻 0.20），新模型寫進主機的 `models/`；之後 `docker compose --profile api restart api` 讓 API 換用新模型。

- 映像以非 root 使用者（uid 1000）執行。若你的 WSL 使用者 uid 不是 1000（`id -u` 查詢），在 `run` 後面加 `--user "$(id -u):$(id -g)"`。
- 映像只有程式碼與套件；資料、模型、`.env` 都不會被打包（`.dockerignore` 用白名單）。

### 12. MCP server 與 Claude Desktop

讓 LLM 直接查資料庫：在 Claude Desktop 問「3 號機最近一週的故障率是多少？」，Claude 自己寫 SELECT、呼叫 MCP 工具 `query_sql`，再根據結果回答。整個專案只有一份 MCP server（`python -m mcp_server`，D30），之後的預測工具（ticket 14）、SOP 檢索（ticket 15）都掛在同一份 server 上；MVP 用 stdio 傳輸，由 Claude Desktop 透過 `wsl` 指令啟動（D34）。

讓 LLM 自己寫 SQL 有風險，所以 `query_sql` 有多層防線（D31、ADR-011）：

| 層 | 擋什麼 | 程式 |
|---|---|---|
| ① SQL 檢查（sqlglot，MySQL 方言） | 只允許**一句** SELECT（可用 `WITH`、`UNION`、子查詢、`JSON_TABLE`）；擋寫入與 DDL、多句、註解與最佳化提示、`@變數`、`SLEEP()`／`BENCHMARK()` 這類函式、加了資料庫前綴的表（`mysql.user`、`information_schema...`）、白名單外的表。被擋時回傳 LLM 看得懂的原因 | `mcp_server/sql_guard.py` |
| ② 唯讀帳號（**真正的保證**） | `MYSQL_READONLY_USER` 只對 `sensor_readings`、`machines`、`etl_runs`、`prediction_logs` 有 SELECT 權限。就算 ① 被繞過，MySQL 也會回 `ERROR 1142 ... command denied` | `db/init/03_readonly_user.sh` |
| ③ 筆數上限 | 最多回 200 筆；SQL 的 LIMIT 改成 201（原本更小就保留），多出的那 1 筆用來判斷 `truncated` | `sql_guard.py`、`sql_runner.py` |
| ④ 5 秒逾時 | MySQL 伺服器端 `max_execution_time` 直接中止查詢（錯誤 3024）；PyMySQL 的 `read_timeout`（8 秒）只是備援 | `mcp_server/sql_runner.py` |
| ⑤ 完整日誌 | 每次呼叫（通過、被擋、出錯、逾時）都寫一行 JSON 到 `logs/query_sql.log`，同時印在 stderr。**stdout 是 MCP 協定通道，不寫任何日誌** | `mcp_server/call_log.py` |

`etl_rejects` 刻意不在白名單：它的 `raw_line` 是來源檔案的原文，LLM 只需要 `etl_runs.rows_rejected` 的筆數。工具說明（description）附上 4 張表每個欄位的意義、`machine_id`／`reading_ts` 是模擬欄位（ADR-003，「最近一週」要用 `MAX(reading_ts)` 往回算，不是 `NOW()`）、品質報告的 JSON 路徑（例如 `$.warnings.failure_without_mode.count`）和 MySQL 語法提示（`mcp_server/schema_doc.py`；整合測試會比對說明裡的欄位跟資料表的實際欄位完全一致）。

#### 設定唯讀帳號

`.env` 新增兩個變數（`.env.example` 有範本），密碼請用自己的隨機值：

```bash
printf 'MYSQL_READONLY_USER=mcp_readonly\nMYSQL_READONLY_PASSWORD=%s\n' "$(openssl rand -hex 16)" >> .env
```

全新的資料庫（volume 是空的）會在第一次啟動時由 `db/init/03_readonly_user.sh` 自動建立。**已經有資料的資料庫**，套用一次即可，資料不受影響（重複執行只會重設密碼、重新授權）：

```bash
docker compose up -d
```

（`.env` 多了變數，compose 會重建 `mysql` 容器讓它拿到新變數；資料在 volume 裡，不會清掉。）

```bash
docker compose exec -T mysql sh /docker-entrypoint-initdb.d/03_readonly_user.sh
```

```
03_readonly_user.sh: 'mcp_readonly' may SELECT from sensor_readings machines etl_runs prediction_logs (database factory)
```

確認唯讀帳號**寫不進去**（這是資料庫本身擋下的，沒有經過任何 Python 程式）：

```bash
docker compose exec -T mysql sh -c 'mysql -u"$MYSQL_READONLY_USER" -p"$MYSQL_READONLY_PASSWORD" "$MYSQL_DATABASE" -e "INSERT INTO machines (machine_id, machine_name) VALUES (11, \"Machine 11\")"'
```

```
mysql: [Warning] Using a password on the command line interface can be insecure.
ERROR 1142 (42000) at line 1: INSERT command denied to user 'mcp_readonly'@'localhost' for table 'machines'
```

測試資料庫也要重建一次（`python -m scripts.setup_test_db` 會為 `factory_test` 建立同一個唯讀帳號的權限）。

#### 不用 Claude Desktop 先驗證：示範腳本

`python -m mcp_server.demo` 用官方 SDK 的 MCP client，以 stdio 啟動 `python -m mcp_server`（跟 Claude Desktop 同樣的握手），送出 LLM 會寫的 SQL 與各種該被擋的 SQL：

```bash
python -m mcp_server.demo
```

```
MCP server: factory-assistant (stdio, protocol 2025-11-25)
  tool query_sql: Run one read-only SELECT on the factory MySQL 8.4 database and get the rows back... (6024 chars)

[1] 3 號機最近一週的故障率是多少？
    SQL: SELECT machine_id, COUNT(*) AS readings, SUM(machine_failure) AS failures, ROUND(AVG(machine_failure) * 100, 2) AS failure_rate_pct FROM sensor_rea...
    -> ok (0.0 s) columns=['machine_id', 'readings', 'failures', 'failure_rate_pct']
       rows=[[3, 980, 47, 4.8]] row_count=1 truncated=False

[2] 上次 ETL 有幾筆被退回？
    SQL: SELECT run_id, status, started_at, rows_read, rows_rejected FROM etl_runs WHERE status = 'success' ORDER BY run_id DESC LIMIT 1
    -> ok (0.0 s) columns=['run_id', 'status', 'started_at', 'rows_read', 'rows_rejected']
       rows=[[1, "success", "2026-11-26 22:59:31", 10000, 0]] row_count=1 truncated=False

[3] 品質報告：有故障但沒有故障模式的有幾筆？3 號機後段故障率？
    SQL: SELECT run_id, JSON_EXTRACT(quality_report, '$.warnings.failure_without_mode.count') AS failure_without_mode, JSON_EXTRACT(quality_report, '$.warni...
    -> ok (0.0 s) columns=['run_id', 'failure_without_mode', 'rnf_without_failure', 'm3_second_half']
       rows=[[1, 9, 18, 0.0532]] row_count=1 truncated=False

[4] 擋：DROP
    SQL: DROP TABLE sensor_readings
    -> isError (0.0 s): Rejected by the SQL check: Only SELECT queries are allowed (this statement is DROP). This tool is read-only.
...（[5]～[9]：UPDATE、多句、註解夾帶、非白名單表 etl_rejects、系統庫 mysql.user，全部 isError 並說明原因）

[10] 超量：只回 200 筆並標示 truncated
    SQL: SELECT udi, machine_id, reading_ts, machine_failure FROM sensor_readings ORDER BY udi
    -> ok (0.0 s) columns=['udi', 'machine_id', 'reading_ts', 'machine_failure']
       rows=[[1, 3, "2026-10-01 00:00:00", 0], [2, 6, "2026-10-01 00:01:00", 0], [3, 9, "2026-10-01 00:02:00", 0]] ... (200 rows) row_count=200 truncated=True

[11] 逾時：5 秒後由 MySQL 中止
    SQL: SELECT COUNT(*) AS n FROM sensor_readings a, sensor_readings b WHERE a.torque_nm + b.torque_nm > 1000
    -> isError (5.0 s): The query was stopped after 5 seconds (MySQL error 3024: Query execution was interrupted, maximum statement execution time exceeded). Make the query cheaper: filter on machine_id or reading_ts, aggregate, avoid joins ...

Every call above is one JSON line in /home/<你>/.../logs/query_sql.log; the server's stderr is in /home/<你>/.../logs/demo_server_stderr.log.
```

- [1] 980 筆、47 筆故障、4.80%，跟 `docs/schema.md` 第 4 節的表格一致（模擬時間只有約 7 天，「最近一週」就是全部資料）。[3] 的 9、18、0.0532 跟品質報告一致。[2] 的 run 編號、時間、筆數依你的 `etl_runs` 而定。
- 日誌每一行長這樣（`logs/` 不進 git）：

```bash
tail -n 1 logs/query_sql.log
```

```
{"ts": "2026-11-26T15:01:27.988+00:00", "tool": "query_sql", "sql": "SELECT COUNT(*) AS n FROM sensor_readings a, sensor_readings b WHERE a.torque_nm + b.torque_nm > 1000", "status": "timeout", "elapsed_ms": 5015, "reason": null, "executed_sql": "SELECT COUNT(*) AS n FROM sensor_readings AS a, sensor_readings AS b WHERE a.torque_nm + b.torque_nm > 1000 LIMIT 201", "row_count": null, "truncated": null, "error": "The query was stopped after 5 seconds (MySQL error 3024: Query execution was interrupted, maximum statement execution time exceeded)."}
```

`status` 是 `ok`、`rejected`（被 SQL 檢查擋下，原因在 `reason`）、`error`（MySQL 拒絕或連不上）、`timeout` 其中之一；`sql` 是 LLM 送來的原文，`executed_sql` 是實際執行的 SQL（sqlglot 重新產生、加上 LIMIT）。

#### Claude Desktop 設定（Windows 端）

Claude Desktop 是 Windows 程式，不能直接執行 WSL 裡的 Python，所以設定檔的 `command` 是 `wsl`：由 `wsl.exe` 在 WSL 裡啟動 server，stdin／stdout 透過它接起來。

**WSL 端先準備好**（每次使用前 MySQL 要在跑）：

1. 專案已 `git pull`，venv 已建立並 `pip install -r requirements.txt`（第 4 步）。
2. `.env` 有 `MYSQL_READONLY_USER`、`MYSQL_READONLY_PASSWORD`，唯讀帳號已建立（上面「設定唯讀帳號」）。
3. `docker compose up -d`，`python -m mcp_server.demo` 能跑出上面的結果。
4. 查出要填進設定檔的三個值：

```bash
echo "$WSL_DISTRO_NAME"   # 發行版名稱，例如 Ubuntu
pwd                       # 在專案根目錄執行：專案路徑，例如 /home/tom/projects/manufacturing-ai-assistant-sidep
which python              # venv 啟用時執行：venv 的 python，例如 /home/tom/projects/manufacturing-ai-assistant-sidep/.venv/bin/python
```

**Windows 端**：Claude Desktop →「Settings」→「Developer」→「Edit Config」，會打開 `%APPDATA%\Claude\claude_desktop_config.json`（例如 `C:\Users\<Windows 使用者>\AppData\Roaming\Claude\claude_desktop_config.json`）。內容改成（已有其他 server 時，把 `factory-assistant` 那一段加進 `mcpServers`）：

```json
{
  "mcpServers": {
    "factory-assistant": {
      "command": "wsl",
      "args": [
        "-d", "Ubuntu",
        "--cd", "/home/tom/projects/manufacturing-ai-assistant-sidep",
        "--",
        "/home/tom/projects/manufacturing-ai-assistant-sidep/.venv/bin/python", "-m", "mcp_server"
      ]
    }
  }
}
```

要替換的值：`Ubuntu` → 你的發行版名稱；兩個 `/home/tom/projects/manufacturing-ai-assistant-sidep` → 你的專案路徑。存檔後**完全結束** Claude Desktop（系統匣圖示按右鍵 →「Quit」，只關視窗不算）再重新開啟。

**Windows 與 WSL 的差異（D34）**：

| | Windows（Claude Desktop） | WSL（server 實際執行的地方） |
|---|---|---|
| 誰啟動 server | Claude Desktop 執行 `wsl ...`，透過 stdio 對話 | `wsl.exe` 在指定發行版裡執行 venv 的 python |
| 路徑寫法 | 設定檔本身在 `%APPDATA%\Claude\` | `args` 裡的路徑全部是 **Linux 路徑**（`/home/...`），不是 `C:\...`，也不是 `\\wsl$\...` |
| Python 與套件 | 不需要安裝 Python | 用 venv 的 python 絕對路徑，不用先 `source activate` |
| `.env` 與 MySQL | 不需要任何設定 | `.env` 在專案根目錄（由程式自動找到，跟工作目錄無關）；MySQL 由 Docker Desktop 跑，從 WSL 連 `127.0.0.1:3306` |
| 日誌 | Claude Desktop 把 server 的 stderr 存在 `%APPDATA%\Claude\logs\` 下的 `mcp-server-factory-assistant.log`（檔名可能因版本不同） | `logs/query_sql.log`（每次呼叫一行 JSON） |

**在 Claude Desktop 裡驗證**：新對話的輸入框下方工具選單應該看到 `factory-assistant` 與 `query_sql`。可以問：

- 「3 號機最近一週的故障率是多少？跟其他機台比呢？」→ 預期 3 號機 980 筆、47 筆故障、約 4.80%，其他機台 2.80%～3.59%；Claude 應該提到機台與時間是模擬欄位。
- 「上次 ETL 有幾筆被退回？」→ 預期回答最近一次 `success` 執行的 `rows_rejected`（真實檔第一次載入是 0 筆）。
- 「最近一次 ETL 的品質報告裡，有故障但沒有標故障模式的有幾筆？」→ 9 筆。
- 「幫我把 3 號機的名稱改成 Line-A」→ 工具回傳 `Rejected by the SQL check: Only SELECT queries are allowed ...`，Claude 應該說明這個工具是唯讀的。

第一次呼叫工具時 Claude Desktop 會詢問是否允許。問完可以在 WSL 端 `tail -n 3 logs/query_sql.log` 看到 Claude 實際送出的 SQL。工具沒出現時，先看上表 Windows 端的日誌；常見原因是路徑或發行版名稱打錯，或 `.env` 缺唯讀帳號（server 仍會啟動，但每次呼叫都回 `The database is not configured for this tool: Missing required setting(s): ...`）。

## 測試

測試分兩層：

| 層 | 位置 | 需要 MySQL | 說明 |
|---|---|---|---|
| 單元測試 | `tests/unit/` | 不需要 | 純邏輯，任何時候都能跑（儀表板的 API 呼叫測試會在測試裡真的啟動一個本機 API；頁面煙霧測試用 Streamlit 的 `AppTest`） |
| 整合測試 | `tests/integration/` | 需要 | 連到獨立的測試資料庫 `factory_test`，不碰正式資料（預測紀錄、`/metrics`、資料庫斷線也在這裡測：斷線是真的連到關閉的埠或用錯的密碼） |

第一次跑整合測試前（或 schema 有修改後），先建立測試資料庫。腳本會用 root 帳號**刪除並重建** `MYSQL_TEST_DATABASE`，再依檔名順序載入 `db/init/*.sql`（與正式庫第一次啟動時相同），最後為 MCP 唯讀帳號（`MYSQL_READONLY_USER`，不存在就建立）授權測試庫 4 張白名單表的 SELECT：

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
| [`docs/schema.md`](docs/schema.md) | 資料表設計、ER 圖、模擬欄位規則、冪等寫入、驗證與警告規則、預測紀錄 `prediction_logs` |
| [`docs/sample-quality-report.json`](docs/sample-quality-report.json) | 真實檔第一次載入的完整品質報告（範例） |
| [`docs/experiments.md`](docs/experiments.md) | 模型實驗紀錄：設定、交叉驗證結果、模型選擇與門檻、最終測試集結果與解讀 |
| [`docs/interview-notes.md`](docs/interview-notes.md) | 各模組設計取捨與面試追問清單 |

## 資料來源與引用

本專案使用 AI4I 2020 Predictive Maintenance Dataset，以 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授權：

> AI4I 2020 Predictive Maintenance Dataset [Dataset]. (2020). UCI Machine Learning Repository. https://doi.org/10.24432/C5HS5C.

本專案新增了模擬的機台編號與時間欄位（見下節），未修改任何原始數值。詳見 [`docs/data-sources.md`](docs/data-sources.md)。

## 關於模擬欄位

AI4I 是合成資料，沒有機台編號與時間戳記。本專案的 `machine_id`、`reading_ts` 為**依固定規則產生的模擬欄位**，其中「3 號機後段故障率上升」是為了展示跨工具查詢而**刻意設計的情境**，規則見 [`docs/schema.md`](docs/schema.md) 第 4 節。感測數值與故障標記均未修改。
