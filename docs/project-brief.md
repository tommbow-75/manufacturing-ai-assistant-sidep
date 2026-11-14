# 製造現場 AI 助理（Manufacturing AI Assistant）

> 給 Claude Code 的專案說明。請先讀完整份文件，再開始動手。

## 0. 背景與目標

我（專案擁有者）要在 **2027 年 1 月**面試三個職缺，這個專案是求職作品集的主力。

| 公司 | 職缺 | 專案要對應的重點 |
|---|---|---|
| 金像電子 | AI大數據工程師 | ETL、SQL／NoSQL、統計與機器學習、預測性維護／品質模型、模型部署、儀表板 |
| 台光電子 | AI FDE 工程師 | AI 工具導入、MCP／API 串接、Dify／n8n 工作流、可重複使用的範本、成效追蹤 |
| 廣達電腦 | AI應用與平台開發 | Python／Linux／Docker／API 服務、RAG、Agent／Tool Use／MCP、地端 LLM 推論、向量資料庫 |

**專案一句話**：用公開製造資料集，做出「資料管線 → 預測模型 → API／儀表板 → 能查資料、跑預測、檢索 SOP 的 LLM 助理」的完整流程，背景設定在 PCB／電子製造現場。

**時程**：2026/11/05 開始，**2026/12/10 前要有可展示的 MVP**（用來投履歷），12 月底前打磨完成。每週可投入約 12 到 15 小時。

## 1. 工作原則（請 Claude Code 務必遵守）

我會用 AI 協助開發，但**面試時我必須能自己解釋每個核心模組**。所以：

1. **每個模組完成後，用白話說明設計理由與取捨**，並指出「面試官可能會追問的 3 個問題」。
2. 核心邏輯（ETL 增量載入、特徵處理、RAG 檢索與評估、MCP 工具定義）**先解釋方案，等我確認再寫**，不要一次生成整包。
3. 不要過度設計：不引入我不需要的框架（例如不用 LangChain 全家桶，除非我同意）。優先用標準函式庫與少量成熟套件。
4. 每個模組都要有：README 段落、基本測試、錯誤處理、可重現的執行步驟。
5. 所有設定（密碼、API key）放 `.env`，不得寫進程式碼或提交進 git。`.env.example` 要提供。
6. 使用繁體中文（台灣）與我溝通；程式碼註解與 commit message 可用英文，README 用繁體中文。

## 2. 環境

- 作業系統：Windows。Linux 相關工作用 **WSL2**（我要順便練 Linux）。
- Node.js 用 nvm-windows 管理（如需前端工具）。
- 桌電有獨立顯卡（**型號與 VRAM 待我補充：`<GPU_MODEL> / <VRAM_GB>`**），LLM 地端推論會用到。
- 版本管理：Git，我很熟。每個里程碑一個 tag。
- 資料庫：MySQL（主）。NoSQL 只做輕量示範（見 4.7）。

## 3. 資料集（公開、無公司機密）

優先順序：

1. **AI4I 2020 Predictive Maintenance Dataset**（UCI）：機台感測資料與故障標記，適合預測性維護。
2. **SECOM**（UCI）：半導體製程資料，欄位多、極度不平衡，適合展示資料清洗與特徵篩選。

動手前請先確認下載來源與授權，並把來源寫進 `docs/data-sources.md`。**不得使用我公司的任何內部資料。**

製程文件（SOP）：自行撰寫或改寫 5 到 10 份 PCB 製程相關的虛構 SOP／異常處理手冊（Markdown 或 PDF），內容基於我的 PCB 製程設計經驗，但不含任何真實公司機密。放在 `data/sop/`。

## 4. 系統架構與模組

```
資料來源(CSV) ─► [ETL] ─► MySQL ─► [ML 訓練] ─► 模型檔
                              │                    │
                              ▼                    ▼
                         [儀表板]            [FastAPI 服務]
                              │                    │
                              └──────┬─────────────┘
                                     ▼
              [LLM 助理] ◄── MCP server（工具：query_sql / predict / search_sop）
                   ▲
                   └── RAG（SOP 文件 → 向量庫）
```

### 4.1 資料層（對應金像）
- Python ETL：讀取 CSV → 清洗 → 型別轉換 → 寫入 MySQL。
- 要支援**增量載入**與**冪等**（重跑不會重複寫入）。
- 資料品質檢查：缺值、範圍、重複，產出品質報告。
- 資料表設計寫成 `docs/schema.md`，附 ER 圖。

### 4.2 模型層（對應金像）
- scikit-learn 做故障預測（baseline 先用邏輯迴歸，再試隨機森林、梯度提升）。
- 重點展示：不平衡資料處理、交叉驗證、**用 recall／precision／PR-AUC 說明取捨**，不要只看 accuracy。
- 實驗記錄寫在 `docs/experiments.md`。
- 補充：用我熟悉的 SPC 概念（管制圖、Cpk）當作對照基準或特徵。

### 4.3 服務層（對應廣達、金像）
- FastAPI 提供 `/predict`、`/health`、`/metrics`（簡單即可）。
- Docker 與 docker-compose 一鍵啟動（API + MySQL）。
- 簡單的模型監控：記錄預測分佈，示範資料漂移的偵測概念。

### 4.4 儀表板（對應金像）
- Streamlit 儀表板：機台狀態、故障風險、關鍵指標趨勢。

### 4.5 RAG（對應廣達、台光）
- SOP 文件切塊 → embedding → 向量庫（Chroma 或 Qdrant，擇一）。
- 需要**簡單的檢索評估**：準備 15 到 20 組「問題 → 應命中的文件」，量測 top-k 命中率。
- 理解並能說明：切塊大小、重疊、embedding 模型選擇、檢索失敗的常見原因。

### 4.6 MCP server 與工具（對應台光、廣達）
- 用官方 Python SDK 寫 MCP server，暴露三個工具：
  - `query_sql`：唯讀、參數化查詢（**注意 SQL 注入與權限限制**）
  - `predict`：呼叫 FastAPI 的預測服務
  - `search_sop`：呼叫 RAG 檢索
- 用 Claude 或本機模型當 LLM，能完成「3 號機良率下降，可能是什麼原因？」這類跨工具問題。

### 4.7 地端推論與工作流（對應廣達、台光）
- **Ollama** 在本機跑小型量化模型，記錄：模型、量化方式、VRAM 用量、延遲、每秒 token 數。數字寫進 `docs/local-llm-benchmark.md`。
- 了解並能說明 vLLM 的批次處理與 KV cache 概念（先讀文件，不一定要實作）。
- 在 **n8n 或 Dify** 做一條工作流（例如「每日異常摘要」：查資料 → 預測 → LLM 產生摘要 → 寄出）。
- NoSQL：用 MongoDB 或 Redis 做一個小示範（例如快取預測結果或儲存對話紀錄），能說明為何選它即可。

## 5. 建議目錄結構

```
manufacturing-ai-assistant/
├── README.md
├── docker-compose.yml
├── .env.example
├── data/
│   ├── raw/                 # 原始資料（不進 git）
│   └── sop/                 # 虛構 SOP 文件
├── docs/
│   ├── data-sources.md
│   ├── schema.md
│   ├── experiments.md
│   ├── local-llm-benchmark.md
│   └── interview-notes.md   # 每個模組的「面試追問清單」
├── etl/
├── ml/
├── api/
├── dashboard/
├── rag/
├── mcp_server/
├── workflows/               # n8n / Dify 匯出檔
└── tests/
```

## 6. 里程碑

| 日期 | 里程碑 | 完成標準 |
|---|---|---|
| 11/5–11/18 | **M1 資料線** | ETL 可重跑、資料進 MySQL、品質報告、`schema.md` |
| 11/19–12/2 | **M2 模型＋服務＋儀表板** | 模型實驗記錄、FastAPI＋Docker 可啟動、Streamlit 儀表板可看 |
| 12/3–12/10 | **M3 MVP（可投履歷）** | RAG 可檢索、MCP server 三個工具可用、README 含啟動步驟與架構圖 |
| 12/11–12/16 | **M4 工作流與地端推論** | n8n／Dify 一條流程、Ollama benchmark 文件 |
| 12/17–12/31 | **M5 打磨** | 測試補齊、2 到 3 分鐘 demo 影片、`interview-notes.md` 完成 |

**MVP 最低標準（12/10）**：資料進庫 → 一個可用的預測 API → RAG 能回答 SOP 問題 → 一個 MCP 工具被 LLM 成功呼叫 → README 可讓別人照著跑起來。其餘功能延後。

## 7. 第一週任務（先做這些）

1. 建立專案骨架與 git repo，設定 `.env.example`、`.gitignore`。
2. 在 WSL2 與 Docker Desktop 確認環境可用，用 docker-compose 啟動 MySQL。
3. 下載 AI4I 資料集，寫 `docs/data-sources.md`。
4. 設計資料表（`docs/schema.md`），先提出方案給我確認。
5. 寫 ETL 第一版：載入、清洗、寫入 MySQL，並讓它可重複執行。
6. 為 ETL 寫基本測試與資料品質檢查。
7. 完成後，寫出「ETL 面試追問清單」到 `docs/interview-notes.md`。

## 8. 驗收清單（每個模組都要過）

- [ ] 別人照 README 能在乾淨環境跑起來
- [ ] 有基本測試且通過
- [ ] 有錯誤處理，不會因單筆壞資料整個中斷
- [ ] 我能不看程式碼，口頭講出設計理由與取捨
- [ ] `interview-notes.md` 已更新

## 9. 範圍外（避免偏離）

- 不做深度學習訓練（本專案以傳統 ML 為主）。
- 不做前端重度設計與使用者登入系統。
- 不使用公司內部資料。
- 不在此專案混入水晶手鍊網站或 wrist-pose 的內容。
