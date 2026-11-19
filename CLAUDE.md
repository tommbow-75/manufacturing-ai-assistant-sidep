# CLAUDE.md — 製造現場 AI 助理（Manufacturing AI Assistant）

> 完整背景、職缺對應與里程碑細節見 `docs/project-brief.md`。**所有設計決策見 `docs/decision-tree.md`（D1–D42）**，實作前先查對應的決策。本檔只放每次工作都要遵守的規則與速查資訊。

## 專案定位

求職作品集（2027/01 面試：金像 AI 大數據、台光 AI FDE、廣達 AI 應用與平台）。
用公開製造資料集，做出「ETL → MySQL → 預測模型 → FastAPI／Streamlit → 能查資料、跑預測、檢索 SOP 的 LLM 助理（MCP）」完整流程，情境設定為 PCB／電子製造現場。

**擁有者必須能在面試中親口解釋每個核心模組**——這是所有工作原則的出發點。

## 溝通與語言

- 與我溝通：**繁體中文（台灣用語）**。
- README、`docs/`：繁體中文。
- 程式碼、註解、commit message：英文。

## 工作方式（必須遵守）

1. **先提案、等確認、再寫**：以下核心邏輯一律先用白話說明方案與取捨，等我回覆確認後才動手實作，不要一次生成整包：
   - ETL 增量載入與冪等策略
   - 資料表設計（schema）
   - 特徵處理與不平衡資料處理
   - RAG 切塊、embedding、檢索與評估
   - MCP 工具定義（特別是 `query_sql` 的安全設計）
2. **每完成一個模組**，回報：
   - 設計理由與取捨（白話）
   - 「面試官可能追問的 3 個問題」＋建議回答方向，並同步寫入 `docs/interview-notes.md`
3. **小步前進**：一次只做一個可驗證的步驟，完成後告訴我如何自己跑起來驗證。
4. **不過度設計**：優先標準函式庫與少量成熟套件。**不使用 LangChain / LlamaIndex 等大型框架**，除非我明確同意。新增任何相依套件前先說明理由。
5. **不做深度學習訓練**；以傳統 ML（scikit-learn）為主。只「使用」現成模型（embedding、LLM），不訓練。
6. **機器學習觀念教學分兩層**：系統設計提問時簡單引導（2–3 句）；程式實作時深入講解（白話、類比、實例、自我檢查題）。`decision-tree.md` 中標 📌 的項目要特別深入講。
7. **不談時程與工時**：時程由擁有者自行控管。
8. **不使用中國的模型**（LLM、embedding 皆然）；例外只在 D40 檢查點由擁有者決定。

## 每個模組的完成定義（Definition of Done）

- [ ] README 有該模組段落（用途、執行步驟、設定項）
- [ ] 基本測試（pytest）且通過
- [ ] 錯誤處理：單筆壞資料只記錄並跳過，不中斷整批
- [ ] 可重現的執行指令（從乾淨環境照做能跑）
- [ ] `docs/interview-notes.md` 已更新

## 安全與資料規範（硬性）

- 所有密碼、API key、連線字串放 `.env`，**絕不寫進程式碼或提交 git**；新增設定時同步更新 `.env.example`（只放假值）。
- `data/raw/`、模型檔、向量庫持久化目錄不進 git。
- **只用公開資料集**與自行撰寫的虛構 SOP；不得出現任何真實公司內部資料、機密製程參數或客戶名稱。
- 新資料來源要先確認下載來源與授權，記錄於 `docs/data-sources.md`。
- `query_sql` 必須：唯讀 DB 帳號、參數化查詢或白名單查詢、限制可查表格與回傳筆數、設逾時。

## 技術棧（已決定）

| 層 | 選擇 |
|---|---|
| 語言 | Python 3.11+ |
| 資料庫 | MySQL 8.4（主）；MongoDB（M4，對話紀錄） |
| ETL | 內建 `csv` + PyMySQL + python-dotenv |
| ML | pandas、scikit-learn（LogReg → RandomForest → Gradient Boosting）；Pipeline + joblib |
| 服務 | FastAPI（`/predict`、`/health`、`/metrics`） |
| 儀表板 | Streamlit |
| 向量庫 | Qdrant（docker-compose） |
| Embedding | `granite-embedding` 多語言版 via Ollama（暫定，D24） |
| 地端 LLM | Ollama（docker-compose + GPU）；非中國模型（D40） |
| MCP | 官方 Python SDK；工具：`query_sql`、`predict_machine_risk`、`predict`、`search_sop`；MVP 用 stdio + Claude Desktop |
| M4 client | 自寫工具呼叫循環 + 薄介面；先接 `claude-sonnet-5-5`，`.env` 切換 Ollama（暫定，D40） |
| 工作流 | n8n + Mailpit |
| 部署 | Docker Compose（以 profiles 分組） |
| 測試／CI | pytest（單元 + MySQL 整合）、GitHub Actions |

## 📍 實作時必須停下來確認的檢查點

- **D40／D24**：實作到 M4 client 時，重新確認是否使用 Claude API（費用），或改回 Qwen + bge-m3（推翻不用中國模型的原則）。
- **D18**：ETL 品質報告出爐後，若「Machine failure=1 但無任何故障模式」筆數遠多於預期，回頭討論改採 B。
- `decision-tree.md`「未討論的假設」各項，到相關模組時逐一確認。

## 開發環境

- 擁有者本機：Windows + **WSL2**（Linux 指令一律以 WSL2/bash 為準）+ Docker Desktop。
- 指令範例請給 bash 版本；若 Windows 端有差異（路徑、換行字元）要特別註明。
- 建議 `.gitattributes` 統一 LF，避免 WSL/Windows 換行問題。
- Git：每個里程碑打 tag（`m1-data`、`m2-model-service`、`m3-mvp`、`m4-workflow-llm`、`m5-polish`）。

## 目錄結構

```
├── CLAUDE.md
├── README.md
├── docker-compose.yml
├── db/init/         # MySQL 初始化 SQL（容器首次啟動執行）
├── .env.example
├── data/
│   ├── raw/          # 原始資料（不進 git）
│   └── sop/          # 虛構 SOP（5–10 份，Markdown）
├── docs/
│   ├── project-brief.md       # 原始專案說明（完整版）
│   ├── data-sources.md
│   ├── schema.md              # 含 ER 圖（Mermaid）
│   ├── decision-tree.md       # 系統設計決策（D1–D42）
│   ├── experiments.md
│   ├── local-llm-benchmark.md
│   └── interview-notes.md     # 各模組面試追問清單
├── etl/  ml/  api/  dashboard/  rag/  mcp_server/
├── workflows/        # n8n / Dify 匯出檔
└── tests/
```

## 各模組重點速查

- **ETL（etl/）**：CSV → 清洗 → 型別轉換 → MySQL；增量載入＋冪等（重跑不重複寫入）；品質報告（缺值、範圍、重複）。
- **ML（ml/）**：處理不平衡資料、交叉驗證；以 **recall / precision / PR-AUC** 說明取捨，不只看 accuracy；SPC（管制圖、Cpk）作為對照基準或特徵；實驗寫入 `docs/experiments.md`。
- **API（api/）**：FastAPI；記錄預測分佈，示範資料漂移偵測概念。
- **Dashboard（dashboard/）**：機台狀態、故障風險、關鍵指標趨勢。
- **RAG（rag/）**：SOP 切塊 → embedding → 向量庫；15–20 組「問題 → 應命中文件」量測 top-k 命中率；能說明切塊大小、重疊、embedding 選擇、檢索失敗原因。
- **MCP（mcp_server/）**：三工具；目標能回答跨工具問題，例如「3 號機良率下降，可能是什麼原因？」。
- **地端推論**：Ollama benchmark（模型、量化、VRAM、延遲、tokens/s）寫入 `docs/local-llm-benchmark.md`；能口述 vLLM 批次與 KV cache 概念。

## 已確認的設計

- 資料表設計見 `docs/schema.md`（2026-11-18 確認）：只存清洗後資料＋`etl_rejects`；`udi` 為主鍵；冪等用 `ON DUPLICATE KEY UPDATE` + `row_hash`。
- 模擬欄位：`machine_id` 1–10（有偏重分配，3 號機後段故障較多）、`reading_ts` 自 2026-10-01 起每筆 1 分鐘（約 7 天）。只新增欄位，不改感測值與標記。

## 資料集

1. **AI4I 2020 Predictive Maintenance**（UCI）— 主資料集，預測性維護。
2. **SECOM**（UCI）— 延到 M5 選做（D5）。

## 里程碑

| 期間 | 里程碑 | 完成標準 |
|---|---|---|
| 11/05–11/18 | M1 資料線 | ETL 可重跑、資料進 MySQL、品質報告、`schema.md` |
| 11/19–12/02 | M2 模型＋服務＋儀表板 | 實驗記錄、FastAPI＋Docker 可啟動、Streamlit 可看 |
| 12/03–12/10 | **M3 MVP（投履歷）** | RAG 可檢索、MCP 三工具可用、README 含啟動步驟與架構圖 |
| 12/11–12/16 | M4 工作流與地端推論 | n8n／Dify 一條流程、Ollama benchmark |
| 12/17–12/31 | M5 打磨 | 測試補齊、2–3 分鐘 demo 影片、`interview-notes.md` 完成 |

**MVP 最低標準（12/10）**：資料進庫 → 可用的預測 API → RAG 能回答 SOP 問題 → 至少一個 MCP 工具被 LLM 成功呼叫 → README 可讓別人照著跑起來。時間不夠時，其餘功能一律延後，優先守住這條主線。


## 範圍外

- 深度學習訓練
- 重度前端設計、使用者登入系統
- 任何公司內部資料
- 水晶手鍊網站、wrist-pose 等其他專案內容
