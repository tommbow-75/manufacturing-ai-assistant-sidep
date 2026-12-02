# 製造現場 AI 助理（Manufacturing AI Assistant）

以公開資料集 AI4I 2020 做出「ETL → MySQL → 預測模型 → API／儀表板 → LLM 助理（RAG＋MCP）」的完整流程，情境為 PCB／電子製造現場。決策依據見 `docs/design-tree.md` 與 `docs/adr/`。

## Language

### 資料與 ETL

**AI4I 2020**:
UCI 公開的合成預測性維護資料集，1 萬筆、含五種故障模式，是本專案的主資料集（D1）。
_Avoid_: 真實產線資料、公司資料

**udi**:
AI4I 原始的流水號，作為 `sensor_readings` 的主鍵（自然鍵），是冪等寫入的基礎。
_Avoid_: id、自動遞增 id

**機台編號（machine_id）**:
依 D3 規則模擬產生的整數 1–10，代表資料來自哪台機台；不是原始欄位，也不當模型特徵。
_Avoid_: Product ID、M 機台、產品編號

**Product ID**:
AI4I 原始的產品序號（如 `M14860`），開頭字母 L／M／H 對應品質等級，與機台無關。
_Avoid_: 機台編號、機台 ID

**品質等級（Type／quality_type）**:
產品的 L／M／H 三級品質分類，建模時拆成三個 0/1 欄位。
_Avoid_: 機型、機台類型

**模擬欄位**:
原始資料沒有、由專案依固定規則新增的欄位（`machine_id`、`reading_ts`），文件中必須明確標示。
_Avoid_: 補值、修正資料

**增量載入**:
只處理「新增或變動」的資料；本專案以檔案雜湊加逐筆 `row_hash` 兩層判斷（D6）。
_Avoid_: 差異同步、只載新檔

**冪等（Idempotent）**:
同一份資料不論跑幾次 ETL，資料庫的結果都一樣、不會重複寫入。
_Avoid_: 增量（兩者不同：增量講「處理哪些」，冪等講「重跑結果不變」）

**row_hash**:
單筆資料內容的雜湊值，用來判斷這筆資料是新增、更新還是未變動。
_Avoid_: checksum、版本號

**錯誤（Error）／警告（Warning）**:
驗證的兩個等級：錯誤會被退回並寫進 `etl_rejects`；警告照常寫入，只列進品質報告（D7）。
_Avoid_: 髒資料（太籠統）、自動修正

**品質報告（Quality Report）**:
每次 ETL 產生的資料品質統計，存在 `etl_runs.quality_report`（JSON 型別）（D10）。
_Avoid_: 錯誤日誌、log

### 故障與現場

**故障模式**:
AI4I 的五種故障成因：TWF（刀具磨耗）、HDF（散熱不良）、PWF（功率異常）、OSF（過負荷）、RNF（隨機故障）。
_Avoid_: 故障類別、錯誤碼

**Machine failure**:
AI4I 的整體故障標籤（0/1），是模型的預測目標。
_Avoid_: 故障模式（後者是成因，不是預測目標）

**標記不一致**:
標籤之間互相矛盾的資料，例如第 ① 類「Machine failure=1 卻沒有任何故障模式」（D18 📌）。
_Avoid_: 錯誤資料、髒資料

**標籤雜訊（Label Noise）**:
訓練標籤本身有錯或不可靠；原則是可以清理訓練集，但不能清理測試集。
_Avoid_: 資料雜訊（後者泛指特徵的雜訊）

**SOP**:
本專案的虛構標準作業程序文件，放在 `data/sop/`，是 RAG 的檢索來源（D26–D28）。目前 5 份是 Claude 撰寫、待擁有者審閱的草稿（`status: draft`）。
_Avoid_: 手冊、公司文件

**OCAP**:
Out-of-Control Action Plan，管制圖失控時的處置計畫，寫在 QA-001。
_Avoid_: 異常處理流程（太籠統）

### 模型與統計

**PR-AUC**:
精確率–召回率曲線下的面積，用於不平衡資料的模型選擇（D13）。
_Avoid_: AUC、ROC-AUC、準確率

**成本法門檻**:
依「漏報成本 : 誤報成本」（預設 10:1）找出總成本最低的判定門檻（D13）。
_Avoid_: 最佳門檻（沒說依據）、0.5 門檻

**漏報／誤報**:
漏報是實際故障卻判定正常（FN）；誤報是實際正常卻判定故障（FP）。
_Avoid_: 誤判（沒有區分方向）

**類別權重（class_weight）**:
訓練時加重少數類別樣本的權重，以處理不平衡資料（D14）。
_Avoid_: 過採樣、SMOTE

**衍生特徵**:
從原始欄位計算出、對應故障成因的特徵：溫差、功率、磨耗 × 扭力（D15）。
_Avoid_: 特徵工程（太籠統）

**最終測試集**:
切出來的 20% 資料，只在最後評估時使用一次，開發過程不得偷看（D17）。
_Avoid_: 驗證集（交叉驗證的折才叫驗證）

**主力模型**:
`python -m ml.select` 選出、由 `models/current.json` 指向的模型，API 與 MCP 工具都用它（D13、ADR-006）。
_Avoid_: 最佳模型（差距常在雜訊內）、最終模型（05 的基準線也叫 final_model）

**Out-of-fold（OOF）機率**:
開發集每一筆由「訓練時沒看過它」的那一折模型算出的機率，用來找成本法門檻，模擬上線後遇到新資料。
_Avoid_: 驗證集機率、訓練機率（最終模型在訓練資料上的機率會過度自信）

**Pipeline**:
scikit-learn 中把前處理和模型綁成一個物件的機制，用 joblib 存檔（D19）。
_Avoid_: 資料管線（ETL 那條才叫資料管線）

**訓練與服務不一致（training-serving skew）**:
模型上線後收到的輸入，跟訓練時看到的不是同一回事（特徵算法、欄位、單位、套件版本不同），模型照樣給出數字但意義已經錯了。本專案用 Pipeline 把特徵計算綁進模型、API 只收原始讀值、載入時檢查 scikit-learn 版本與輸入欄位來防止（D19、D20、ADR-008）。
_Avoid_: 漂移（漂移是真實世界的資料變了，skew 是我們自己的程式送錯了）

**優雅降級**:
依賴缺失時（例如沒有模型檔、資料庫斷線），服務照常啟動並回報明確的錯誤或改用替代行為，而不是整個崩潰（預測 API 沒有模型時回 503）。
_Avoid_: 容錯（太籠統）

**SPC／管制圖**:
統計製程管制；本專案用 ±3σ 規則當模型的對照基準，並在儀表板顯示管制圖（D16）。
_Avoid_: 異常偵測模型

**Cpk**:
製程能力指數，衡量製程相對於規格界限的表現；本專案以功率 3,500–9,000 W 計算。
_Avoid_: 良率

**PSI**:
Population Stability Index，比較線上預測資料與訓練資料分布的漂移指標，由 `/metrics` 計算（D21）。每個特徵用訓練時的 10 分位切點分箱，Σ(實際 − 基準) × ln(實際 ÷ 基準)；< 0.1 穩定（`stable`）、0.1～0.25 注意（`watch`）、> 0.25 警示（`alert`），業界經驗值（`ml/drift.py`）。
_Avoid_: 準確率下降、模型衰退（PSI 量的是輸入分布，不是準確率）

**漂移（Drift）**:
線上資料的分布偏離訓練資料，使模型可能失準。PSI 看得到的是**資料漂移**（輸入分布變了）。
_Avoid_: 異常（單筆異常不等於整體漂移）

**概念漂移（Concept drift）**:
輸入分布沒變，但「什麼樣的讀值會故障」的關係變了（例如換了更耐磨的刀具）。PSI 看不到，要等真實結果回來、比較預測與實際才發現。
_Avoid_: 資料漂移（那是輸入分布本身變了）

**預測紀錄（prediction_logs）**:
`POST /predict` 每回答一筆讀值寫一列：模型版本、原始讀值、機率、門檻、判定、時間、`request_id`。在回應送出後寫入，寫不進去只記警告、不影響預測（D21）。
_Avoid_: 稽核紀錄、交易紀錄（它是盡力而為的監控資料，可能少幾批）

### RAG

**RAG**:
檢索增強生成：先從 SOP 向量庫檢索相關段落，再讓 LLM 依據段落回答並引用出處。
_Avoid_: 知識庫問答、微調

**SOP 格式檢查**:
`python -m rag.sop_check` 檢查 SOP 是否符合範本：YAML 欄位、7 個固定章節（目的、適用範圍、權責、名詞定義、作業步驟、異常處理、紀錄與參考文件）、「現象｜可能原因｜處置方式」表格（D26，`docs/sop-format.md`）。
_Avoid_: 內容審查（檢查器只看格式，內容正確與否靠人審閱）

**切塊（Chunk）**:
SOP 依 `##` 標題切出的段落，超過約 500 字再細切，重疊約 80 字（D25）。
_Avoid_: 分頁、段落（一般用法）

**embedding**:
把文字轉成向量的模型；本專案暫定 `granite-embedding` 多語言版（D24）。
_Avoid_: 編碼器、LLM

**相似度門檻**:
`search_sop` 回傳結果的最低相似度，低於門檻視為「找不到」，用評估題組校正（D33）。
_Avoid_: top-k（兩者不同：top-k 限數量，門檻限品質）

**Hit@k／MRR**:
檢索評估指標：Hit@k 是正確文件是否出現在前 k 名；MRR 是正確文件名次倒數的平均（D29）。名次＝第一個屬於正確文件的段落排第幾（`docs/retrieval-eval.md`）。
_Avoid_: 準確率、召回率

**評估題組／負例**:
`data/eval/retrieval_questions.yaml`：20 題有標準答案（`doc_id`＋應命中章節）的檢索評估題，加上與 SOP 無關的負例題；負例不計入指標，只用來校正相似度門檻（D29、D33）。
_Avoid_: 測試集（那是模型的最終測試集，D17）

### MCP 與 LLM

**MCP**:
Model Context Protocol，讓 LLM 以標準方式呼叫外部工具的協定；本專案提供 4 個工具（D30–D34）。
_Avoid_: API、外掛、plugin

**MCP 工具**:
`query_sql`、`predict_machine_risk`、`predict`、`search_sop` 四個，由同一個 MCP server 提供。
_Avoid_: function、指令

**縱深防禦（Defense in Depth）**:
多層獨立的防線，任何一層失效仍有其他層保護；`query_sql` 的安全設計原則（D31）。
_Avoid_: SQL 過濾、黑名單

**唯讀帳號**:
只有 SELECT 權限、且限於白名單資料表的 MySQL 帳號，是 `query_sql` 真正的安全保證。
_Avoid_: root、應用程式帳號

**stdio／HTTP 傳輸**:
MCP server 與 client 的連線方式：MVP 用 stdio（由 Claude Desktop 啟動），M4 加上 HTTP（D34）。
_Avoid_: API 模式

**工具呼叫循環（Tool-use Loop）**:
M4 自寫 client 的核心：LLM 要求呼叫工具 → 執行 → 把結果送回 → 直到 LLM 給出最終回答（D40）。
_Avoid_: Agent 框架、LangChain

**薄介面**:
隔離 LLM 供應商差異的最小抽象層，用 `.env` 切換 Claude 或 Ollama（D40）。
_Avoid_: SDK、框架

**地端推論**:
在家用電腦上用 Ollama 執行 LLM 和 embedding，資料不出機器（D38–D40）。
_Avoid_: 本機訓練、離線模型

### 工程與交付

**里程碑（M1–M5）**:
專案的五個階段，各自對應一個 git tag（`m1-data`、`m2-model-service`、`m3-mvp`、`m4-workflow-llm`、`m5-polish`）。
_Avoid_: Sprint、版本

**MVP**:
最小可展示版本：資料進庫 → 預測 API → RAG 回答 SOP 問題 → 至少一個 MCP 工具被 LLM 成功呼叫 → README 可讓人照著跑。
_Avoid_: Demo（demo 是展示方式，MVP 是範圍）

**compose profiles**:
Docker Compose 的服務分組機制，讓使用者只啟動需要的服務（D39）。
_Avoid_: 環境、stack

**檢查點（📍）**:
設計樹中標示「實作到此要停下來，請擁有者重新確認」的決策（如 D24、D40、D18）。
_Avoid_: 待辦、TODO
