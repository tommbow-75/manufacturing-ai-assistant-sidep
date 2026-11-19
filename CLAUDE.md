# CLAUDE.md — 製造現場 AI 助理（Manufacturing AI Assistant）

> 背景、職缺對應、里程碑與日期見 `docs/project-brief.md`。**所有設計決策見 `docs/decision-tree.md`（D1–D42），實作任何模組前先查對應決策。** 本檔只放每次工作都要遵守的規則與速查資訊。

## 專案定位

用公開資料集做出「ETL → MySQL → 預測模型 → FastAPI／Streamlit → 能查資料、跑預測、檢索 SOP 的 LLM 助理（RAG＋MCP）」，情境為 PCB／電子製造現場。資料集：AI4I 2020 為主，SECOM 選做（D5）。

**擁有者必須能在面試中親口解釋每個核心模組**——這是所有工作原則的出發點。

## 溝通與語言

- 一律使用**繁體中文**跟使用者溝通。

## 工作方式（必須遵守）

1. **每完成一個模組**：回報設計理由與取捨，以及「面試官可能追問的 3 個問題」＋回答方向，同步寫入 `docs/interview-notes.md`。
2. **不做深度學習訓練**；以 scikit-learn 為主，只「使用」現成模型（embedding、LLM）。
3. **ML 觀念教學分兩層**：設計提問時簡單引導（2–3 句）；程式實作時深入講解（白話、類比、實例、自我檢查題）。`decision-tree.md` 標 📌 的項目要特別深入。
4. **不談時程與工時**：時程由擁有者自行控管。
5. **不使用中國的模型**（LLM、embedding 皆然）；例外只在 D40 檢查點由擁有者決定。

## 每個模組的完成定義（Definition of Done）

- [ ] README 有該模組段落（用途、執行步驟、設定項）
- [ ] 基本測試（pytest）且通過
- [ ] 錯誤處理：單筆壞資料只記錄並跳過，不中斷整批
- [ ] 可重現的執行指令（從乾淨環境照做能跑）
- [ ] `docs/interview-notes.md` 已更新

## 安全與資料規範（硬性）

- 密碼、API key、連線字串只放 `.env`，**絕不寫進程式碼或提交 git**；新增設定時同步更新 `.env.example`（只放假值）。
- `data/raw/`、模型檔、向量庫持久化目錄不進 git。
- **只用公開資料集**與自行撰寫的虛構 SOP；不得出現真實公司內部資料、機密製程參數或客戶名稱。新資料來源先確認授權並記錄於 `docs/data-sources.md`。
- `query_sql` 必須有唯讀帳號、資料表白名單、筆數上限與逾時（完整防線見 D31）。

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

## 開發環境與流程

- 擁有者本機：Windows + **WSL2**（指令一律給 bash 版本，Windows 端有差異要註明）+ Docker Desktop；開發只用家用電腦（D38）。
- **開發流程**：Claude 在雲端撰寫程式碼並推送；擁有者在本機 `git pull` 後執行。Claude 無法存取擁有者電腦上的資料或服務，需要實際資料的步驟要給擁有者可執行的指令。
- Git：每個里程碑打 tag（`m1-data`、`m2-model-service`、`m3-mvp`、`m4-workflow-llm`、`m5-polish`）。

## 目錄結構

```
├── docker-compose.yml   .env.example   db/init/（MySQL 初始化 SQL）
├── data/raw/            # 原始資料（不進 git）
├── data/sop/            # 虛構 SOP（Markdown）
├── docs/                # project-brief, decision-tree, schema, data-sources,
│                        # experiments, local-llm-benchmark, interview-notes
├── etl/  ml/  api/  dashboard/  rag/  mcp_server/
├── workflows/           # n8n 匯出檔
└── tests/
```

## MVP 主線（優先順序判斷依據）

資料進庫 → 可用的預測 API → RAG 能回答 SOP 問題 → 至少一個 MCP 工具被 LLM 成功呼叫 → README 可讓別人照著跑起來。

