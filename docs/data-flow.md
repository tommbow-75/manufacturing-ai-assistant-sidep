# 系統資料流

本文件把**目前已實作**（MVP，ticket 00–16）的資料流畫成 11 張圖，內容依程式碼整理（2026-12-29）。尚未實作的項目（MCP HTTP、自寫 LLM client、MongoDB、n8n）不在圖中，見 [作業票](../.scratch/tickets/README.md)。

| 圖 | 回答的問題 |
|---|---|
| [1. 系統總覽](#1-系統總覽) | 資料從哪裡來、存在哪裡、誰在用？ |
| [2. ETL](#2-etlcsv--mysql) | 一份 CSV 怎麼變成資料表？壞資料去哪裡？ |
| [3. 模型選擇](#3-模型選擇mysql--模型檔) | 讀值怎麼變成模型檔和門檻？ |
| [4. 預測與漂移](#4-預測與漂移api--prediction_logs) | 一次 `/predict` 寫了什麼？`/metrics` 讀了什麼？ |
| [5. 儀表板](#5-監控儀表板) | 四個區塊的數字各從哪裡來？ |
| [6. SOP 索引](#6-sop-索引markdown--qdrant) | SOP 怎麼變成向量？ |
| [7. 檢索評估](#7-檢索評估與門檻校正) | `SOP_MIN_SCORE` 是怎麼定出來的？ |
| [8. `query_sql`](#8-mcp-工具query_sql) | LLM 寫的 SQL 要過哪幾關？ |
| [9. 預測工具](#9-mcp-工具predict_machine_risk-與-predict) | 兩個預測工具差在哪裡？ |
| [10. `search_sop`](#10-mcp-工具search_sop) | 問題怎麼變成有出處的段落？ |
| [11. 跨工具問答](#11-跨工具問答3-號機良率下降可能是什麼原因) | 一句提問會走過哪些資料流？ |
| [12. 資料存放對照表](#12-資料存放對照表) | 每個資料表和檔案由誰寫、由誰讀？ |

**圖例**：藍色＝程式、綠色＝資料庫、黃色＝檔案、紫色＝人或外部程式、紅色＝退回、錯誤或查無結果；第 5 張圖的白色＝頁面區塊。流程圖中，實線＝主要資料流，虛線＝設定、紀錄或盡力而為（失敗不影響主流程）的寫入。

## 1. 系統總覽

系統有兩條資料線：**感測資料線**（CSV → MySQL → 模型 → API）和 **SOP 線**（Markdown → Qdrant），兩條線在 MCP server 匯合。

```mermaid
flowchart TD
    CSV["ai4i2020.csv<br/>10,000 筆"]:::file --> ETL["etl.load<br/>驗證、載入"]:::proc
    ETL -->|"讀值、退回列、<br/>品質報告"| DB[("MySQL<br/>factory")]:::db
    DB -->|讀值與標記| SEL["ml.select<br/>選模型、定門檻"]:::proc
    SEL --> MODEL["models/<br/>模型與門檻"]:::file
    MODEL -->|啟動時載入| API["預測 API<br/>FastAPI :8000"]:::proc
    API <-.->|"寫入預測紀錄，<br/>讀回最近 500 筆算 PSI"| DB

    SOP["data/sop/*.md<br/>5 份 SOP"]:::file --> IDX["rag.index<br/>切塊、建索引"]:::proc
    IDX <-->|文字換向量| OLL["Ollama :11434<br/>granite-embedding"]:::proc
    IDX -->|段落 + 向量| QD[("Qdrant :6333<br/>SOP 向量")]:::db

    DB -->|歷史讀值| DASH["儀表板<br/>Streamlit :8501"]:::proc
    API -->|風險分數、漂移| DASH
    DB -->|唯讀帳號查詢| MCP["MCP server<br/>4 個工具"]:::proc
    API -->|故障機率| MCP
    QD -->|SOP 段落| MCP
    OLL <-->|問題換向量| MCP

    DASH --> ENG["工程師<br/>瀏覽器"]:::ext
    MCP <-->|MCP over stdio| CD["Claude Desktop"]:::ext

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
    classDef ext fill:#eadcff,stroke:#7a4cc2,color:#28123f
```

重點：

- **模型只有 API 會載入來服務**。儀表板和 MCP 都透過 `/predict` 取得分數，所以版本、門檻和預測紀錄只有一份（D32）。
- **API 不讀資料庫來做預測**。`/predict` 需要的東西都在請求和模型檔裡；資料庫停掉時預測照常，只有 `/metrics` 會回 503。
- MCP server 和 `rag.*` 指令在 WSL 的 venv 執行；MySQL、Qdrant、Ollama、API、儀表板在 Docker Compose 執行。

## 2. ETL：CSV → MySQL

指令：`python -m etl.load data/raw/ai4i2020.csv`（[`etl/load.py`](../etl/load.py)）

```mermaid
flowchart TD
    CSV["ai4i2020.csv"]:::file --> HASH["計算整檔 SHA-256"]:::proc
    HASH --> SAME{"和最近一次成功的<br/>檔案相同？"}
    SAME -->|"相同，且沒有 --force"| SKIP[("etl_runs<br/>status = skipped")]:::db
    SAME -->|不同| START[("etl_runs<br/>status = running")]:::db
    START --> READ["逐列讀取<br/>保留行號與原文"]:::proc

    subgraph TX["同一個交易：全部成功或全部不寫入（D9）"]
        READ --> VAL{"RowValidator<br/>錯誤級規則"}
        VAL -->|不通過| REJ[("etl_rejects<br/>行號、原文、原因")]:::bad
        VAL -->|通過| SIM["產生模擬欄位<br/>machine_id、reading_ts"]:::proc
        SIM --> QUAL["QualityReport<br/>只統計警告，不改資料"]:::proc
        SIM --> UP["計算 row_hash 後 UPSERT<br/>鍵為 udi"]:::proc
        UP -->|"新增／更新／未變動"| SR[("sensor_readings")]:::db
        QUAL --> OK[("etl_runs<br/>status = success<br/>+ quality_report")]:::db
    end

    OK -->|commit 之後| RPT["reports/quality/<br/>run_N.json"]:::file
    TX -.->|任何例外：rollback| FAIL[("etl_runs<br/>status = failed<br/>+ error_message")]:::bad

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
    classDef bad fill:#ffdcd8,stroke:#c0392b,color:#3f0f0a
```

重點：

- **兩層雜湊**：檔案雜湊決定整份要不要跳過，`row_hash` 決定單列要不要更新（ADR-004）。
- **兩條連線**：資料走交易連線，`running`／`failed`／`skipped` 走另一條自動提交的連線，所以 rollback 之後仍留有失敗紀錄（ADR-005）。
- 品質報告檔在 commit 之後才寫。寫檔失敗不影響這次載入，資料庫裡的 `quality_report` 才是正本。

## 3. 模型選擇：MySQL → 模型檔

指令：`python -m ml.select`，之後 `python -m ml.select --evaluate-test` 只跑一次（[`ml/select.py`](../ml/select.py)）

```mermaid
flowchart TD
    SR[("sensor_readings")]:::db -->|"6 個原始欄位<br/>+ machine_failure"| SPLIT["分層切分 80／20<br/>seed 42"]:::proc
    SPLIT -->|8,000 筆| DEV["開發集"]:::file
    SPLIT -->|"2,000 筆，封存"| TEST["最終測試集"]:::file

    DEV --> CV["5 折交叉驗證<br/>3 種模型 × 有無類別權重"]:::proc
    CV -->|"PR-AUC 最高的<br/>加權模型"| PRI["主模型設定"]:::proc
    PRI --> OOF["out-of-fold 機率"]:::proc
    OOF -->|"漏報：誤報 = 10：1<br/>成本最低"| TH["判定門檻"]:::proc
    PRI --> FIT["用整個開發集重新訓練"]:::proc
    FIT --> BASE["漂移基準<br/>特徵與機率的分箱比例"]:::proc
    OOF --> BASE

    FIT --> JOB["models/版本.joblib<br/>特徵工程 + 模型"]:::file
    TH --> META["models/版本.json<br/>門檻、CV 結果、漂移基準"]:::file
    BASE --> META
    JOB --> CUR["models/current.json<br/>指向目前版本"]:::file
    META --> CUR
    TH --> COST["reports/<br/>threshold-cost-版本.csv"]:::file

    CUR --> EVAL["--evaluate-test"]:::proc
    TEST --> EVAL
    EVAL -->|測試結果| META
    EVAL -->|"登記已用過，<br/>第二次會拒絕"| LED["models/<br/>test-set-ledger.json"]:::file

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
```

重點：

- **不讀故障模式、`machine_id`、`reading_ts`**，從源頭避免資料洩漏（`ml/data.py`）。
- **特徵工程在 Pipeline 裡面**：API 只送原始讀值，訓練和服務使用同一段特徵程式（ADR-008）。
- `python -m ml.train`（ticket 05 的基準模型）讀同一份資料，也會寫 `.joblib` 和 `.json`，但**不寫 `current.json`**，所以不會被 API 載入。

## 4. 預測與漂移：API ↔ `prediction_logs`

程式：[`api/main.py`](../api/main.py)、[`api/prediction_log.py`](../api/prediction_log.py)、[`ml/drift.py`](../ml/drift.py)

```mermaid
sequenceDiagram
    autonumber
    participant C as 呼叫端<br/>儀表板、MCP、curl
    participant A as 預測 API
    participant M as models/
    participant D as MySQL<br/>prediction_logs

    Note over A,M: 啟動時載入一次；<br/>沒有模型時每次請求都會重試
    A->>M: 讀 current.json
    M-->>A: Pipeline、門檻、漂移基準

    rect rgba(47, 111, 208, 0.12)
    Note over C,D: POST /predict
    C->>A: readings（1～1,000 筆原始讀值）
    A->>A: Pipeline 算機率，再和門檻比較
    A-->>C: request_id、模型版本、門檻、機率、判定
    A-)D: 回應之後才寫入，每筆讀值一列
    Note right of D: 寫入失敗只記一行警告，<br/>不影響已送出的回應
    end

    rect rgba(43, 138, 75, 0.12)
    Note over C,D: GET /metrics
    C->>A: 要求漂移指標
    A->>D: 同一模型版本最近 500 筆
    D-->>A: 原始讀值 + 故障機率
    A->>A: 重算 11 個特徵，和訓練基準比較 PSI
    A-->>C: 每項 PSI 與等級、整體等級
    end
```

重點：

- 少於 200 筆（`DRIFT_MIN_SAMPLES`）時不算 PSI，回報 `insufficient_data`。
- 等級：PSI < 0.1 穩定、0.1～0.25 注意、> 0.25 警示。
- **所有呼叫端共用同一個漂移視窗**。儀表板的定期計算、`predict_machine_risk` 重複查同一台機台、`predict` 的假設值都會寫進 `prediction_logs`，資料表也沒有欄位記錄呼叫來源。大量 what-if 提問因此可能讓 PSI 偏高，不代表產線真的漂移。

## 5. 監控儀表板

程式：[`dashboard/app.py`](../dashboard/app.py)、[`dashboard/data.py`](../dashboard/data.py)

```mermaid
flowchart LR
    SR[("MySQL<br/>sensor_readings")]:::db
    API["預測 API"]:::proc
    PL[("MySQL<br/>prediction_logs")]:::db

    SR -->|"每台機台最新一筆<br/>快取 60 秒"| S1["1. 機台狀態"]:::view
    S1 <-->|"POST /predict<br/>送 10 筆讀值，取回機率<br/>快取 300 秒"| API
    SR -->|"每天每台的<br/>讀值數與故障數<br/>快取 60 秒"| S2["2. 故障率趨勢<br/>3 號機對其他 9 台"]:::view
    SR -->|"扭力與轉速<br/>快取 60 秒"| S3["3. SPC 與 Cpk<br/>先換算成功率 W"]:::view
    API -->|"GET /metrics<br/>不快取"| S4["4. 漂移指標"]:::view

    API <-.->|"寫入預測紀錄，<br/>讀回最近 500 筆"| PL

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef view fill:#ffffff,stroke:#2f6fd0,color:#10233f
```

| 停掉的服務 | 1. 機台狀態 | 2. 趨勢 | 3. SPC | 4. 漂移 |
|---|---|---|---|---|
| 預測 API | 只剩讀值，沒有分數 | 正常 | 正常 | 顯示原因 |
| MySQL | 顯示原因 | 顯示原因 | 顯示原因 | 顯示原因（API 回 503） |

表格描述快取過期之後的狀態；只有成功的結果會進快取，所以服務恢復後重新整理就會更新。

## 6. SOP 索引：Markdown → Qdrant

指令：`python -m rag.index`（[`rag/index.py`](../rag/index.py)、[`rag/store.py`](../rag/store.py)）

```mermaid
flowchart TD
    MD["data/sop/*.md<br/>YAML 欄位 + 7 個章節"]:::file --> CHECK{"sop_check<br/>格式檢查"}
    CHECK -->|"任何一份不通過"| STOP["列出錯誤<br/>整批不建立索引"]:::bad
    CHECK -->|全部通過| CHUNK["切塊 SOP_CHUNKING<br/>fixed：500 字、重疊 80 字"]:::proc
    CHUNK --> ID["每段產生固定 id<br/>與 content_hash"]:::proc
    ID --> DIFF{"和 Qdrant 裡<br/>現有的雜湊比較"}
    QD[("Qdrant collection<br/>sop__切塊方式__模型")]:::db -->|現有 id 與雜湊| DIFF
    DIFF -->|未變動| KEEP["略過，不重算向量"]:::proc
    DIFF -->|新增或更新| EMB["Ollama /api/embed<br/>granite-embedding:278m"]:::proc
    DIFF -->|來源已不存在| DEL["刪除段落"]:::proc
    EMB -->|"向量 + 文字 + doc_id、<br/>章節、製程、故障碼"| QD
    DEL --> QD

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
    classDef bad fill:#ffdcd8,stroke:#c0392b,color:#3f0f0a
```

重點：每種「切塊方式 × embedding 模型」各有自己的 collection，因為不同模型的向量不能互相比較。換模型或切塊方式之後要重跑 `rag.index`。

## 7. 檢索評估與門檻校正

指令：`python -m rag.evaluate`（[`rag/evaluate.py`](../rag/evaluate.py)、[`rag/calibration.py`](../rag/calibration.py)）

```mermaid
flowchart LR
    Q["retrieval_questions.yaml<br/>20 題 + 負例 8 題"]:::file --> EV["rag.evaluate<br/>逐題檢索"]:::proc
    SOP["data/sop/*.md"]:::file -->|先更新索引| EV
    EV <-->|"heading 與 fixed<br/>兩種索引"| QD[("Qdrant")]:::db
    EV <-->|文字換向量| OLL["Ollama"]:::proc
    EV -->|正確文件的名次| MET["Hit@1、Hit@3、MRR"]:::proc
    EV -->|"正例與負例的分數"| CAL["門檻校正<br/>至少保留 95% 正例"]:::proc
    MET --> REP["reports/<br/>retrieval-eval-時間.md"]:::file
    CAL --> REP
    REP -.->|"擁有者判讀後<br/>手動填入"| ENV[".env<br/>SOP_MIN_SCORE<br/>SOP_CHUNKING"]:::file
    ENV -.-> TOOL["search_sop"]:::proc

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
```

重點：評估結果**不會自動生效**。校正值（`granite-embedding:278m` 為 0.60）要手動填進 `.env`；`.env.example` 留空，留空就沒有門檻。

## 8. MCP 工具：`query_sql`

程式：[`mcp_server/query_sql.py`](../mcp_server/query_sql.py)、[`sql_guard.py`](../mcp_server/sql_guard.py)、[`sql_runner.py`](../mcp_server/sql_runner.py)

```mermaid
flowchart TD
    LLM["Claude Desktop<br/>LLM 寫出 SELECT"]:::ext --> G1{"sql_guard<br/>語法檢查"}
    G1 -->|不通過| R1["rejected<br/>原因與改法"]:::bad
    G1 -->|通過| CAP["加上 LIMIT 201<br/>由語法樹重新產生 SQL"]:::proc
    CAP --> RUN["唯讀帳號 mcp_readonly<br/>伺服器端逾時 5 秒"]:::proc
    RUN <--> DB[("MySQL<br/>sensor_readings、machines、<br/>etl_runs、prediction_logs")]:::db
    RUN -->|超過 5 秒| R2["timeout<br/>建議縮小查詢"]:::bad
    RUN -->|MySQL 拒絕| R3["error<br/>錯誤訊息"]:::bad
    RUN -->|成功| OUT["最多 200 列 JSON<br/>超過時 truncated = true"]:::proc
    OUT --> BACK["回到 LLM"]:::ext
    R1 --> BACK
    R2 --> BACK
    R3 --> BACK
    BACK -.->|"每次呼叫都記一行"| LOG["logs/query_sql.log"]:::file

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
    classDef ext fill:#eadcff,stroke:#7a4cc2,color:#28123f
    classDef bad fill:#ffdcd8,stroke:#c0392b,color:#3f0f0a
```

重點：

- `sql_guard` 只放行單一 `SELECT`、只能讀 4 張白名單表，並拒絕註解、變數、鎖定讀取和 `SLEEP` 這類函式。
- 語法檢查是外層，**真正的保證是唯讀帳號的權限**（ADR-011）。
- `etl_rejects` 不在白名單，因為 `raw_line` 是來源檔的原文。

## 9. MCP 工具：`predict_machine_risk` 與 `predict`

程式：[`mcp_server/predict_tools.py`](../mcp_server/predict_tools.py)、[`machine_readings.py`](../mcp_server/machine_readings.py)、[`predict_api.py`](../mcp_server/predict_api.py)

```mermaid
flowchart LR
    Q1["3 號機現在<br/>有風險嗎？"]:::ext --> T1["predict_machine_risk<br/>機台 1～10、最近 1～50 筆"]:::proc
    Q2["扭力 60 Nm<br/>會怎樣？"]:::ext --> T2["predict<br/>1～20 組自訂讀值"]:::proc

    T1 -->|"固定 SQL<br/>唯讀帳號"| SR[("MySQL<br/>sensor_readings")]:::db
    SR -->|該機台最新讀值| CALL["call_predict<br/>POST /predict"]:::proc
    T2 -->|LLM 提供的假設值| CALL
    CALL <--> API["預測 API"]:::proc
    API -.->|兩種預測都寫入| PL[("MySQL<br/>prediction_logs")]:::db

    CALL -->|"最新、最高、平均機率<br/>與超過門檻的筆數"| O1["真實狀態摘要"]:::ext
    CALL -->|"逐筆機率<br/>hypothetical = true"| O2["假設結果"]:::ext

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef ext fill:#eadcff,stroke:#7a4cc2,color:#28123f
```

重點：兩個工具分開，是為了不讓「假設值的結果」被當成「機台的真實狀態」。每次執行也各自寫入 `logs/predict_machine_risk.log` 和 `logs/predict.log`；參數不合規格的呼叫會先被 MCP SDK 擋下，不會留在這兩個檔案裡。

## 10. MCP 工具：`search_sop`

程式：[`mcp_server/search_sop.py`](../mcp_server/search_sop.py)、[`rag/store.py`](../rag/store.py)

```mermaid
flowchart TD
    Q["鑽孔斷針該怎麼處理？<br/>可選：製程、故障碼"]:::ext --> EMB["Ollama<br/>問題換成向量"]:::proc
    EMB --> SEARCH["餘弦相似度檢索<br/>先套用過濾條件，取前 5 段"]:::proc
    SEARCH <--> QD[("Qdrant")]:::db
    SEARCH --> TH{"分數 ≥<br/>SOP_MIN_SCORE？"}
    TH -->|有段落達標| HIT["段落 + doc_id、章節、分數<br/>指示：只依段落回答並引用"]:::proc
    TH -->|全部未達標| NONE["found = 0<br/>指示：明說 SOP 沒有涵蓋"]:::bad
    HIT --> LLM["LLM 整理回答"]:::ext
    NONE --> LLM
    LLM -.->|"每次呼叫都記一行"| LOG["logs/search_sop.log"]:::file

    classDef proc fill:#dbe9ff,stroke:#2f6fd0,color:#10233f
    classDef db fill:#d6f2df,stroke:#2b8a4b,color:#0f2e1a
    classDef file fill:#fff1c9,stroke:#b98a12,color:#3a2c05
    classDef ext fill:#eadcff,stroke:#7a4cc2,color:#28123f
    classDef bad fill:#ffdcd8,stroke:#c0392b,color:#3f0f0a
```

重點：向量檢索一定會回傳最近的幾段，不管多不相關，所以要靠門檻才能說「不知道」。`SOP_MIN_SCORE` 留空時不過濾，結果會附上警告。

## 11. 跨工具問答：「3 號機良率下降，可能是什麼原因？」

這是 MCP server 在 `INSTRUCTIONS` 裡**建議**的順序，實際呼叫哪些工具由 LLM 決定。實際對話見 [`docs/demo/cross-tool-qa.md`](demo/cross-tool-qa.md)：第 1 輪沒有查目前風險，追問後才呼叫 `predict_machine_risk`。

```mermaid
sequenceDiagram
    autonumber
    actor U as 工程師
    participant C as Claude Desktop
    participant S as MCP server
    participant D as MySQL
    participant A as 預測 API
    participant Q as Qdrant + Ollama

    U->>C: 3 號機良率下降，可能是什麼原因？
    C->>S: query_sql：同時段 3 號機對其他機台的故障率
    S->>D: 檢查後以唯讀帳號執行
    D-->>S: 各機台故障率
    S-->>C: 查詢結果
    C->>S: query_sql：故障模式與感測值
    S->>D: 檢查後以唯讀帳號執行
    D-->>S: 各模式次數、扭力、磨耗
    S-->>C: 查詢結果
    C->>S: predict_machine_risk(3)
    S->>D: 最新 10 筆讀值
    D-->>S: 原始讀值
    S->>A: POST /predict
    A-->>S: 故障機率、門檻
    A-)D: 寫入 prediction_logs
    S-->>C: 目前風險摘要
    C->>S: search_sop（主要故障模式）
    S->>Q: 問題向量 + 過濾條件
    Q-->>S: 最相關的段落
    S-->>C: 段落與出處
    C-->>U: 數據、可能原因、SOP 步驟與引用
```

## 12. 資料存放對照表

| 資料 | 寫入者 | 讀取者 | 進 git |
|---|---|---|---|
| `data/raw/ai4i2020.csv` | 人工下載 | `etl.load` | 否 |
| `data/sop/*.md` | 人工撰寫 | `rag.index`、`rag.evaluate`、`rag.sop_check`、`rag.token_check` | 是 |
| `data/eval/retrieval_questions.yaml` | 人工撰寫 | `rag.evaluate` | 是 |
| MySQL `machines` | `db/init/01_schema.sql` | `query_sql` | — |
| MySQL `sensor_readings` | `etl.load` | `ml.train`、`ml.select`、儀表板、`query_sql`、`predict_machine_risk`、`scripts.drift_demo` | — |
| MySQL `etl_runs` | `etl.load` | `etl.load`（判斷跳過）、`ml.train`、`ml.select`（記錄資料來源）、`query_sql` | — |
| MySQL `etl_rejects` | `etl.load` | 只供人工查詢，MCP 不能讀 | — |
| MySQL `prediction_logs` | 預測 API | 預測 API（`/metrics`）、`query_sql`、`scripts.drift_demo` | — |
| `models/` | `ml.train`、`ml.select` | 預測 API、`ml.select --evaluate-test` | 否 |
| Qdrant `sop__*` | `rag.index`、`rag.evaluate` | `search_sop`、`rag.search`、`rag.evaluate` | — |
| `reports/` | `etl.load`、`ml.select`、`rag.evaluate` | 人工閱讀 | 否 |
| `logs/*.log` | MCP server 的 4 個工具 | 人工閱讀 | 否 |

## 維護方式

圖是 Mermaid 文字，GitHub 會直接顯示。修改資料的來源、去向或存放位置時，請在同一個 PR 更新對應的圖和第 12 節的表。
