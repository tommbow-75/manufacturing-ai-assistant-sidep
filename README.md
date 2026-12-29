![製造現場 AI 助理封面：電路板上，「3 號機良率下降，可能是什麼原因？」連到 LLM 助理，再透過 MCP 分別查資料、跑預測、查 SOP](docs/images/cover.png)

# 製造現場 AI 助理（Manufacturing AI Assistant）

[![tests](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml/badge.svg)](https://github.com/tommbow-75/manufacturing-ai-assistant-sidep/actions/workflows/tests.yml)

現場工程師用一句話提問，AI 助理就去查機台資料、跑故障預測、翻 SOP，再整理成有數據、有出處的回答。

專案以公開資料集 AI4I 2020 模擬 PCB／電子製造現場，涵蓋資料管線、預測模型、API、監控儀表板，以及透過 MCP 使用這些能力的 LLM 助理。

**目前進度：MVP 已完成**，可以在 Claude Desktop 實際提問。下一步見[計畫](#下一步計畫)。

## 它能做什麼

問「**3 號機良率下降，可能是什麼原因？**」，助理會用到三種能力：

| 能力 | 工具 | 在這題得到什麼 |
|---|---|---|
| 查資料 | `query_sql` | 後半段 3 號機故障率 5.3%，其他機台只有 1.7%；增加最多的是過載（OSF），從 6 次變 15 次 |
| 查 SOP | `search_sop` | 引用 DRL-001〈異常處理〉：檢查舊鑽針是否遇到高扭力加工、換針時間是否遵守 |
| 跑預測 | `predict_machine_risk` | 最新一筆讀值的故障機率低於門檻 0.20，目前沒有立即風險 |

助理也會主動說明資料的限制：資料庫沒有「良率」欄位，所以它改用故障率當替代指標。上面的預測結果來自追問「那 3 號機現在的風險呢？」，完整對話見[問答紀錄](docs/demo/cross-tool-qa.md)。另有 `predict` 工具，可以預測任意一組自訂讀值。

同一份資料也有監控儀表板，顯示機台狀態、故障率趨勢、SPC 管制圖和資料漂移：

![監控儀表板的故障率趨勢：3 號機持續上升，其他 9 台後段下降](docs/images/dashboard-trend.png)

> ⚠️ **模擬資料聲明**：AI4I 2020 是合成資料，沒有機台編號與時間。`machine_id`、`reading_ts` 是依固定規則產生的模擬欄位，「3 號機故障率上升」是為了展示而**刻意設計的情境**，不是資料本身的發現。感測數值與故障標記都沒有修改。規則見 [`docs/schema.md`](docs/schema.md) 第 4 節與 [ADR-003](docs/adr/003-simulated-machine-and-time.md)。

## 架構

```mermaid
flowchart LR
    CSV["AI4I 2020 CSV"] -->|ETL| DB[("MySQL")]
    DB -->|訓練| MODEL["預測模型<br/>scikit-learn"]
    MODEL --> API["預測 API<br/>FastAPI"]
    DB --> DASH["監控儀表板<br/>Streamlit"]
    API --> DASH
    SOP["SOP 文件"] -->|"切塊、embedding"| QD[("Qdrant")]
    USER["Claude Desktop"] <-->|MCP| MCP["MCP server<br/>4 個工具"]
    MCP --> DB
    MCP --> API
    MCP --> QD
```

| 模組 | 技術 | 設計重點 |
|---|---|---|
| 資料管線 `etl/` | Python、MySQL 8.4 | 可重複執行、只寫入有變動的資料；壞資料退回並記錄原因，每次成功載入都產生品質報告 |
| 預測模型 `ml/` | scikit-learn | 以 PR-AUC 選模型，用「漏報成本 = 誤報的 10 倍」決定判定門檻 |
| 預測 API `api/` | FastAPI、Docker | 每次預測都留紀錄，並以 PSI 監控資料漂移 |
| 儀表板 `dashboard/` | Streamlit | API 或資料庫停掉時，其餘區塊照常顯示 |
| SOP 檢索 `rag/` | Qdrant、Ollama（granite-embedding） | 用自建題組評估檢索品質，低於相似度門檻的內容不回傳 |
| MCP server `mcp_server/` | MCP Python SDK | LLM 寫的 SQL 要通過語法檢查、唯讀帳號、筆數上限和逾時 |

## 成果

| 項目 | 結果 |
|---|---|
| 故障預測（測試集 2,000 筆，只評估一次） | PR-AUC 0.900、recall 0.853、precision 0.753 |
| 與傳統 SPC ±3σ 規則比較（開發集） | recall 0.849，SPC 為 0.181 |
| SOP 檢索（20 題） | 正確文件排第 1 名：16 題；排進前 3 名：17 題 |

AI4I 的故障由明確規則產生，所以預測分數會比真實產線樂觀。SOP 檢索目前只有 5 份文件、20 題，屬於小規模驗證。實驗設定與解讀見 [`docs/experiments.md`](docs/experiments.md) 和 [`docs/retrieval-eval.md`](docs/retrieval-eval.md)。

## 下一步計畫

**接下來：讓助理不依賴 Claude Desktop，並融入日常工作流程**

- [ ] **MCP 改用 HTTP**：加上連線驗證，讓其他程式也能使用這些工具
- [ ] **自寫 LLM client**：自行實作工具呼叫循環，可用設定切換 LLM 供應商
- [ ] **對話紀錄與成效追蹤**：用 MongoDB 記錄工具呼叫成功率、回合數與延遲
- [ ] **地端 LLM 評測**：比較不同模型大小、量化程度和硬體的速度與繁中品質
- [ ] **每日異常摘要**：用 n8n 每天自動查資料、跑預測、產生摘要並寄信

**之後：補強與展示**

- [ ] **擴充 SOP 與評估題組**：加入內容相似的文件，改善檢索的混淆案例與門檻
- [ ] **SECOM 半導體資料集**（選做）：處理欄位多、缺值多的製程資料
- [ ] **Demo 影片**：2～3 分鐘走完一次問答流程

每一項的範圍與驗收條件見[作業票](.scratch/tickets/README.md)。

## 開始使用

需要 Python 3.11+、Docker，以及 Linux 或 Windows WSL2。先[下載 AI4I 2020](docs/data-sources.md) 放到 `data/raw/ai4i2020.csv`，把 `.env.example` 複製成 `.env` 並改掉三個密碼，然後執行：

```bash
docker compose up -d --wait
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m etl.load data/raw/ai4i2020.csv
python -m ml.select
docker compose --profile api --profile dashboard up -d --build
```

完成後開啟 http://localhost:8501 就能看到儀表板。SOP 檢索、Claude Desktop 設定、測試方式與常見錯誤，見[安裝與操作手冊](docs/setup-guide.md)。

## 更多文件

- [安裝與操作手冊](docs/setup-guide.md)：完整步驟、預期輸出、疑難排解
- [設計決策](docs/design-tree.md)與[重大決策紀錄（ADR）](docs/adr/)：為什麼這樣選、放棄了什麼
- [系統資料流](docs/data-flow.md)：從 ETL 到 MCP 工具的 11 張資料流圖
- [資料表設計](docs/schema.md)：ER 圖、驗證規則、模擬欄位規則
- [SOP 格式](docs/sop-format.md)、[embedding 模型查證](docs/embedding-research.md)、[資料集說明](docs/ai4i-data-guide.html)

## 資料來源與授權

程式碼與自撰文件採 [MIT 授權](LICENSE)。`data/sop/` 的 SOP 是為本專案撰寫的虛構文件，不是任何公司的真實作業程序。

資料集不在 repo 內，依 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用：

> AI4I 2020 Predictive Maintenance Dataset [Dataset]. (2020). UCI Machine Learning Repository. https://doi.org/10.24432/C5HS5C.
