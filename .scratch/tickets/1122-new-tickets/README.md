# 作業票總覽：製造現場 AI 助理（1122 版）

> 依 `docs/design-tree.md`（D1–D42）與 `docs/adr/` 垂直切分（tracer bullet）。每張票穿過資料、邏輯、介面、測試，完成後可獨立驗收。編號依相依順序排列：被依賴的票編號在前。

## 跟舊版（`manufacturing-ai-assistant/`）的差異

- **舊 01「專案骨架與 CI」已完成**（分支 `feat/v0.1.0-project-scaffold-ci`），新版直接沿用，不另立票；新 01「ETL 最窄路徑」在它之上，第一張票就產出看得見的功能。因為 `v0.1.0` 已被骨架分支使用，M1 的票從 `v0.1.1` 起編。
- **ETL 拆得更細**：舊 02 拆成「最窄路徑 → 驗證與退回 → 增量跳過與交易」三張，每張都能獨立驗收。
- **新增 `chore` 類型**：MVP 交付（16）與作品集打磨（24）以文件和驗收為主，改用 `chore`。
- **引用 ADR 編號**，並把「未討論的假設」1、4、5、6 分配到對應的票。
- **不需要前置重構票**：目前的程式碼只有 schema 和 docker-compose，沒有要先整理的程式碼。

## 分支命名

`類型/vX.Y.Z-票名`
- 類型：`feat`（新功能）、`fix`（修復）、`chore`（非程式碼任務，例如文件、相依套件）。
- **Y 對應里程碑**（M1 = 0.1、M2 = 0.2……），**Z 是該里程碑內的票序**。
- 里程碑完成時打 tag：`m1-data`、`m2-model-service`、`m3-mvp`、`m4-workflow-llm`、`m5-polish`。

## 票清單

| # | 票 | 里程碑 | Branch | Blocked by |
|---|---|---|---|---|
| 01 | ETL 最窄路徑 | M1 | `feat/v0.1.1-etl-minimal-load` | 舊 01（已完成） |
| 02 | ETL 驗證分級與退回 | M1 | `feat/v0.1.2-etl-validation-rejects` | 01 |
| 03 | ETL 增量跳過與交易保證 | M1 | `feat/v0.1.3-etl-incremental-transaction` | 02 |
| 04 | ETL 資料品質報告 | M1 | `feat/v0.1.4-etl-quality-report` | 02 |
| 05 | 基準模型訓練管線 | M2 | `feat/v0.2.0-baseline-training` | 04 |
| 06 | 模型選擇與成本法門檻 | M2 | `feat/v0.2.1-model-selection-threshold` | 05 |
| 07 | 預測 API 與容器化 | M2 | `feat/v0.2.2-predict-api` | 06 |
| 08 | 預測紀錄與漂移偵測 | M2 | `feat/v0.2.3-prediction-log-drift` | 07 |
| 09 | Streamlit 監控儀表板 | M2 | `feat/v0.2.4-monitoring-dashboard` | 07、08 |
| 10 | SOP 範本、MVP 文件與格式檢查器 | M3 | `feat/v0.3.0-sop-template-checker` | 01 |
| 11 | SOP 向量索引與檢索 | M3 | `feat/v0.3.1-sop-index-search` | 10 |
| 12 | 檢索評估與 embedding 選定 | M3 | `feat/v0.3.2-retrieval-evaluation` | 11 |
| 13 | MCP server 與 query_sql | M3 | `feat/v0.3.3-mcp-query-sql` | 04、08 |
| 14 | MCP 預測工具 | M3 | `feat/v0.3.4-mcp-predict-tools` | 07、13 |
| 15 | MCP search_sop 工具 | M3 | `feat/v0.3.5-mcp-search-sop` | 12、13 |
| 16 | MVP 交付：跨工具問答與 README | M3 | `chore/v0.3.6-mvp-release` | 09、14、15 |
| 17 | MCP HTTP 傳輸與存取控制 | M4 | `feat/v0.4.0-mcp-http-transport` | 16 |
| 18 | 自寫 LLM client（工具呼叫循環） | M4 | `feat/v0.4.1-llm-client-tool-loop` | 16 |
| 19 | 對話紀錄與成效追蹤（MongoDB） | M4 | `feat/v0.4.2-conversation-log-mongodb` | 18 |
| 20 | 地端 LLM 與 benchmark | M4 | `feat/v0.4.3-ollama-llm-benchmark` | 19 |
| 21 | n8n 每日異常摘要 | M4 | `feat/v0.4.4-n8n-anomaly-digest` | 07、18 |
| 22 | 選做 SOP 與困難題擴充 | M5 | `feat/v0.5.0-sop-hard-cases` | 12 |
| 23 | SECOM 特徵篩選（選做） | M5 | `feat/v0.5.1-secom-feature-selection` | 06 |
| 24 | 作品集打磨與 demo | M5 | `chore/v0.5.2-portfolio-polish-demo` | 16、17、20、21 |

## 相依圖

```mermaid
graph LR
    S[舊 01 骨架與 CI ✅] --> 01
    01 --> 02 --> 03
    02 --> 04 --> 05 --> 06 --> 07 --> 08
    07 --> 09
    08 --> 09
    01 --> 10 --> 11 --> 12
    04 --> 13
    08 --> 13
    07 --> 14
    13 --> 14
    12 --> 15
    13 --> 15
    09 --> 16
    14 --> 16
    15 --> 16
    16 --> 17
    16 --> 18 --> 19 --> 20
    07 --> 21
    18 --> 21
    12 --> 22
    06 --> 23
    16 --> 24
    17 --> 24
    20 --> 24
    21 --> 24
```

01 完成後，ETL／模型線（02→09）和 SOP 線（10→12）可以並行；03 和 04 也可以並行。兩條線在 MCP 工具（13–15）匯合。

## 檢查點與假設所在的票

| 項目 | 票 |
|---|---|
| 📍 D18 標記不一致筆數、📌 標籤雜訊講解 | 04 |
| 📍 D40／D24 是否續用 Claude API 與非中國模型 | 18 |
| 🧭 待走訪分支：MCP HTTP 存取控制／對話記憶／n8n 摘要細節／SECOM 範圍／demo 腳本 | 17／18／21／23／24 |
| 未討論的假設 1（Claude Desktop） | 13 |
| 未討論的假設 2（AI4I 授權）、6（WSL 的 Python 版本） | 01 |
| 未討論的假設 3（標記不一致筆數） | 04 |
| 未討論的假設 4、5（記憶體、GPU 支援） | 20 |
| 未討論的假設 8（SOP 不含真實機密） | 10 |
