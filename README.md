# 製造現場 AI 助理（Manufacturing AI Assistant）

[![tests](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml/badge.svg)](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11+-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**一句話：** 讓製造現場的人用一句自然語言，同時問到「資料庫裡發生了什麼、模型怎麼看、SOP 怎麼說」。

用公開資料集（AI4I 2020）做出 `ETL → MySQL → 預測模型 → FastAPI／儀表板 → LLM 助理（RAG ＋ MCP）` 的完整流程，情境設在 PCB／電子製造現場。

> **目前進度：M3 MVP 完成。** 資料管線、預測 API、監控儀表板、SOP 檢索、4 個 MCP 工具都已可用，並在 Claude Desktop 驗收過跨工具問答。自寫 LLM client、對話紀錄（MongoDB）、n8n 排程屬於下一階段，尚未完成。

> ⚠️ **關於資料：** AI4I 2020 是合成資料，沒有機台編號與時間。本專案的 `machine_id`、`reading_ts` 是依固定規則產生的**模擬欄位**，「3 號機後段故障率上升」是為了展示跨工具問答而**刻意設計的情境**，不是資料本身的發現。感測數值與故障標記完全沒有修改（[ADR-003](docs/adr/003-simulated-machine-and-time.md)）。SOP 也是我自己撰寫的虛構文件。

---

## 問題

現場工程師遇到「3 號機最近怪怪的」時，要查三個地方：資料庫看故障紀錄、預測系統看目前風險、SOP 翻處置方式。這背後有四個實際的困難：

| # | 困難 | 為什麼麻煩 |
|---|---|---|
| 1 | **故障很少見**（本資料集 3.4%） | 「永遠猜正常」就有 96.6% 準確率，accuracy 無法評估模型；傳統 SPC ±3σ 管制圖只抓得到少數故障 |
| 2 | **模型上線後沒人盯** | 現場讀值慢慢變了，模型不會報錯，只會默默變不準 |
| 3 | **讓 LLM 直接查資料庫很危險** | LLM 自己寫 SQL，可能 `DROP`、讀到不該讀的表、跑出拖垮資料庫的查詢 |
| 4 | **SOP 問答必須有出處** | 工廠不能接受「憑感覺」的處置建議；答不出來時要說「查不到」，不能亂編 |

## 解法

```mermaid
flowchart LR
    CSV["AI4I 2020 CSV"] -->|"ETL：驗證、退回、品質報告"| DB[("MySQL 8.4")]
    DB -->|"訓練與選模型"| MODEL["scikit-learn Pipeline"]
    MODEL --> API["預測 API（FastAPI）<br/>/predict /health /metrics"]
    API -->|"每次預測寫紀錄"| DB
    API --> DASH["監控儀表板（Streamlit）"]
    DB --> DASH
    SOP["虛構 SOP（Markdown）"] -->|"切塊＋embedding"| QD[("Qdrant")]
    subgraph MCP["MCP server（stdio）"]
        T1["query_sql"]
        T2["predict_machine_risk / predict"]
        T3["search_sop"]
    end
    T1 --> DB
    T2 --> API
    T3 --> QD
    CD["Claude Desktop"] <-->|"MCP"| MCP
```

每個困難對應一個設計，取捨與替代方案都記在 [`docs/adr/`](docs/adr/) 與 [`docs/design-tree.md`](docs/design-tree.md)（D1–D42）：

| 對應困難 | 做法 | 關鍵決策 |
|---|---|---|
| 1 故障罕見 | 用 **PR-AUC** 選模型（不看 accuracy）；用「漏報 : 誤報 = 10 : 1」的**成本法**決定判定門檻；最終測試集只允許評估一次，程式會拒絕第二次 | [ADR-006](docs/adr/006-model-selection-pr-auc-cost-threshold.md)、[ADR-007](docs/adr/007-imbalance-class-weight.md) |
| 2 模型沒人盯 | API 把每次預測記進 `prediction_logs`；`/metrics` 用 **PSI** 比較「最近 500 筆輸入」與訓練分佈；儀表板同時放 SPC 管制圖與 Cpk | D21、D22 |
| 3 LLM 查資料庫 | `query_sql` 做**多層防線**：SQL 解析（單句 SELECT、表白名單、擋註解與系統庫）→ **唯讀資料庫帳號** → 最多 200 筆 → MySQL 端 5 秒逾時 → 每次呼叫寫日誌 | [ADR-011](docs/adr/011-query-sql-defense-in-depth.md) |
| 4 SOP 要有出處 | SOP 切塊後用 embedding 存進 Qdrant；`search_sop` 設**最低相似度門檻**（0.60，用正負例校正），低於門檻就回「查不到」，回傳內容附 `doc_id` 與章節 | [ADR-009](docs/adr/009-vector-db-qdrant.md)、[ADR-010](docs/adr/010-embedding-granite-via-ollama.md) |

另有兩個貫穿全專案的原則：**資料進得來要驗證**（壞資料退回並記錄原因、整檔單一交易、重跑不會重複寫入）；**不使用中國的模型**，embedding 用 `granite-embedding`（[ADR-001](docs/adr/001-no-chinese-models.md)）。

技術棧：Python 3.11、MySQL 8.4、scikit-learn、FastAPI、Streamlit、Qdrant、Ollama、MCP 官方 Python SDK、Docker Compose、pytest、GitHub Actions。

## 成果

### 1. 在 Claude Desktop 問一句話，Claude 自己組合工具

問題：**「3 號機良率下降，可能是什麼原因？」**（這裡的「良率」以沒有故障的讀值比例代替，資料集沒有良品欄位。）

Claude 自己決定呼叫順序：`query_sql` 查故障趨勢與故障模式 → `search_sop` 查處置方式 → 追問時再用 `predict_machine_risk` 看目前風險。回答節錄：

> 3 號機的故障率確實一路往上，主因是過載（OSF），其次是刀具磨耗和電源故障。不過資料庫裡沒有「良率」欄位，我用「故障率」當替代指標。故障不等於不良品，真正的良率還要看品檢數據。
>
> | | 前半 | 後半 |
> |---|---|---|
> | 3 號機故障率 | 4.3% | 5.3% |
> | 其他機台故障率 | 4.8% | 1.7% |
>
> 其他機台後半變好，是因為散熱故障（HDF）整個消失了；3 號機沒有跟著好轉，是因為它的另外三種故障都增加了。
> …DRL-001〈異常處理〉列出的原因是舊鑽針遇到高扭力加工，或產品品質等級改變後沒有重新查扭力上限。…
>
> 另外，這個資料庫的設計是第 4 天起故障刻意集中到 3 號機，機台編號和時間也都是模擬的。以上是示範系統如何追查異常的流程，不是對真實設備的診斷。

完整逐字稿、5 項檢核與**我找到的缺點**（第一輪沒主動看目前風險；追問時把 SOP 的兩列條件混在一起引用）都在 [`docs/demo/cross-tool-qa.md`](docs/demo/cross-tool-qa.md)。

### 2. 監控儀表板

由上到下：機台狀態 → 故障率趨勢 → SPC 管制圖與 Cpk → 漂移指標。API 或資料庫停掉時，只有用到它的區塊顯示原因，其他區塊照常。

<p align="center"><img src="docs/images/dashboard.png" width="640" alt="監控儀表板：機台狀態、故障率趨勢、SPC 管制圖與 Cpk、漂移指標"></p>

### 3. 預測 API：格式錯誤會被擋下，每個回應都附模型版本與門檻

![預測 API：/health、單筆與批次預測、422 驗證錯誤](docs/images/predict-api.png)

### 4. LLM 寫的 SQL 先過防線：只讀、白名單、逾時

下面是 `python -m mcp_server.demo` 的實際輸出：前 3 個查詢成功；`DROP`、`UPDATE`、多句、註解夾帶、非白名單表、系統庫都被擋下；超量截斷為 200 筆；惡意的慢查詢在 5 秒被 MySQL 中止。

![query_sql 防線示範](docs/images/query-sql-guard.png)

### 5. 數字

| 項目 | 結果 |
|---|---|
| 最終測試集（2,000 筆，只評估一次） | PR-AUC **0.900**（亂猜約 0.034）；門檻 0.20 時抓到 **85%** 故障（58／68），精確率 **75%** |
| 模型選擇（開發集 5 折 CV，PR-AUC） | 邏輯迴歸 0.456 → 隨機森林 0.892 → **HistGradientBoosting 0.893**（主力） |
| 對照傳統 SPC ±3σ（開發集 out-of-fold） | SPC 召回 **18%**、精確率 28%；模型召回 **85%**、精確率 80% |
| ETL 品質報告 | 10,000 筆全部載入；自動標出 9 筆「標了故障卻沒有故障模式」、18 筆「有模式卻沒標故障」 |
| SOP 檢索（20 題＋8 題負例，`granite-embedding:278m`） | 正確文件排第 1：**80%**（16／20），前 3 名：85%；門檻 0.60 保留 95% 正例、擋掉 3／8 負例 |
| 品質保證 | 500 多個測試（單元＋MySQL 整合）、CI 每次 push 執行；13 份 ADR、42 項設計決策 |

### 誠實的限制

- **資料是合成的**，「模型很準」不代表真實產線也一樣；這個專案展示的是流程與工程判斷，不是預測效果。
- SOP 檢索的題組只有 20 題；門檻只擋掉 8 題負例中的 3 題（領域相近但 SOP 沒涵蓋的問題分數太高），詳見 [`docs/retrieval-eval.md`](docs/retrieval-eval.md)。
- LLM 的回答仍可能出錯（上面的引用錯誤就是實例），所以每個工具都回傳可驗證的來源，讓人能核對。
- 尚未完成：自寫 LLM client 與工具呼叫循環、對話紀錄、n8n 每日異常摘要、地端 LLM 評測。

## 快速開始

需求：Windows + WSL2（或任一 Linux）、Docker、Python 3.11+。專案請放在 WSL 檔案系統內，不要放 `/mnt/c/`。

```bash
# 1. 依 docs/data-sources.md 下載 AI4I 2020，放到 data/raw/ai4i2020.csv
cp .env.example .env            # 把 .env 裡的三個密碼改成自己的值
docker compose up -d            # MySQL（自動建表與 MCP 唯讀帳號）
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python -m etl.load data/raw/ai4i2020.csv    # ETL：10,000 筆寫入
python -m ml.train && python -m ml.select   # 訓練並選定模型與門檻
docker compose --profile api up -d --build  # 預測 API  → http://127.0.0.1:8000/docs
docker compose --profile dashboard up -d --build   # 儀表板 → http://localhost:8501
```

SOP 檢索與 MCP（沒有 NVIDIA GPU 時，第一行改用 `docker compose -f docker-compose.yml -f docker-compose.cpu.yml --profile rag up -d`）：

```bash
docker compose --profile rag up -d
docker compose exec ollama ollama pull granite-embedding:278m
python -m rag.index
python -m mcp_server.demo cross      # 不用 Claude Desktop，先驗證 4 個工具串得起來
```

最後依[操作手冊第 15 步](docs/walkthrough.md#15-mcp-server-與-claude-desktop)設定 Claude Desktop，就能問「3 號機良率下降，可能是什麼原因？」。

每一步的預期輸出、完成判斷與常見錯誤，都在 **[完整操作手冊](docs/walkthrough.md)**。

## 專案結構與文件

```
etl/  ml/  api/  dashboard/  rag/  mcp_server/    # 各模組程式
db/init/   data/sop/   tests/   docker-compose.yml
```

| 想了解 | 看這裡 |
|---|---|
| 逐步操作、預期輸出 | [`docs/walkthrough.md`](docs/walkthrough.md) |
| 為什麼這樣設計 | [`docs/design-tree.md`](docs/design-tree.md)（D1–D42）、[`docs/adr/`](docs/adr/) |
| 資料表、模擬欄位規則、驗證規則 | [`docs/schema.md`](docs/schema.md) |
| 模型實驗與最終測試集結果 | [`docs/experiments.md`](docs/experiments.md) |
| 檢索評估與門檻校正 | [`docs/retrieval-eval.md`](docs/retrieval-eval.md) |
| 各模組的設計取捨與面試追問 | [`docs/interview-notes.md`](docs/interview-notes.md) |
| 名詞對照 | [`GLOSSARY.md`](GLOSSARY.md) |
| 資料來源與授權 | [`docs/data-sources.md`](docs/data-sources.md) |
| 開發過程（作業票與驗收截圖） | [`.scratch/tickets/`](.scratch/tickets/)：保留作為開發紀錄，不是執行專案需要的檔案 |

測試：`python -m scripts.setup_test_db` 建立測試資料庫後執行 `pytest`；MySQL 沒啟動時整合測試會自動略過，CI 則要求必須執行。

## 資料來源與授權

- 資料集：AI4I 2020 Predictive Maintenance Dataset，UCI Machine Learning Repository，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，https://doi.org/10.24432/C5HS5C 。資料不在 repo 裡（`data/raw/` 不進 git），請自行下載。
- 程式與文件以 [MIT 授權](LICENSE)釋出；`data/sop/` 的 SOP 是為本專案撰寫的虛構文件，不是任何公司的真實作業程序。
