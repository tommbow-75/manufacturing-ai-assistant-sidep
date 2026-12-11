# 教學：作業票 14–16（MCP 預測工具、SOP 檢索、MVP 整合）

> 對應作業票：[14 MCP 預測工具](../../.scratch/tickets/14-mcp-predict-tools.md)、[15 MCP search_sop](../../.scratch/tickets/15-mcp-search-sop.md)、[16 MVP 交付](../../.scratch/tickets/16-mvp-release.md)。
> 對應決策：D30、D32、D33、D34、D42、ADR-003、ADR-011。
> 定位：這是**教學**（理解原理、動手驗證）。面試用的取捨與追問在 [`docs/interview-notes.md`](../interview-notes.md) 的 M3-5、M3-6；本文不重複，只在需要時指過去。
>
> **互動版**：[`14-16-interactive.html`](14-16-interactive.html)（瀏覽器直接開；選問題看該用哪個工具、拉門檻、重播真實的 3 號機對話）。
>
> **進度**：票 14、15、16 都已完成並合併。第 3 章原本是動手前的導讀，現在已有真實逐字稿（[`docs/demo/cross-tool-qa.md`](../demo/cross-tool-qa.md)）；下面第 3 章保留原本的導讀，並在各處補上實際結果。

---

## 先建立全貌：三張票在做同一件事

票 13 讓 LLM「查資料」（`query_sql`）。票 14、15 再給它兩種能力：**算風險**、**查 SOP**。票 16 把這四個工具串起來，回答一個真正的現場問題。

```
使用者（Claude Desktop）
   │  問：「3 號機良率下降，可能是什麼原因？」
   ▼
LLM ──選工具、填參數──►  MCP server（python -m mcp_server，stdio）
                          ├─ query_sql            ─► MySQL（唯讀帳號）        票 13
                          ├─ predict_machine_risk ─► MySQL 撈讀值 ─► /predict   票 14
                          ├─ predict              ─► /predict                  票 14
                          └─ search_sop           ─► Qdrant ＋ Ollama embedding 票 15
```

**一個重要觀念**：MCP server 裡**沒有 LLM**。server 只是「一組寫得很清楚的工具」；決定先呼叫哪個、拿結果再呼叫哪個、最後怎麼寫成答案，全是 LLM（Claude）的工作。所以這三張票的功力，有一半不在「程式怎麼算」，而在「怎麼讓 LLM 用對」。

---

## 第 1 章　票 14：兩個預測工具——工具介面是寫給 LLM 的說明書

### 1.1　LLM 到底看得到什麼

LLM 看不到你的 Python。它對一個工具只知道三樣東西：

| LLM 看到的 | 在程式裡長什麼樣 |
|---|---|
| 名稱 | `server.add_tool(..., name="predict_machine_risk")` |
| 說明文字 | `RISK_DESCRIPTION`、`PREDICT_DESCRIPTION`（`mcp_server/predict_tools.py`） |
| 參數的 JSON Schema | 由函式簽名自動產生：`machine_id: Annotated[int, Field(ge=1, le=10)]` → `minimum: 1, maximum: 10` |

除此之外，server 還有一段 `INSTRUCTIONS`（`mcp_server/server.py`），是整套工具的總說明：「看現況用 `predict_machine_risk`、假設分析用 `predict`、查程序用 `search_sop`……」。

**類比**：你把一個新進同事丟到工具櫃前，只給他每把工具上的標籤和使用說明。他拿錯工具，多半是標籤沒寫好，不是他笨。

### 1.2　為什麼是兩個工具，不是一個

打開 `mcp_server/predict_tools.py` 的兩段說明，各自留意最後一句：

- `predict_machine_risk`：`Do NOT use it for hypothetical values ... that is the predict tool`
- `predict`：`For a machine's current state use predict_machine_risk instead`

兩個工具**互相指路**。原因是這兩個問題長得像、意義卻完全不同：

| | `predict_machine_risk` | `predict` |
|---|---|---|
| 典型問題 | 「3 號機現在風險高嗎？」 | 「如果扭力 60 Nm、轉速 1300 rpm 會怎樣？」 |
| 輸入 | 兩個整數：`machine_id`、`last_n` | 1–20 筆完整讀值（6 個欄位） |
| 讀值從哪來 | server 自己用唯讀帳號從 `sensor_readings` 撈 | LLM 提供，**不查、也不存成機台讀值** |
| 結果標記 | 一般摘要 | `hypothetical: true` ＋ `note` |

最危險的錯誤是「把假設講成現況」：使用者問「如果磨耗到 220 分鐘呢？」，答案裡寫成「3 號機風險 0.93」。拆成兩個工具、而且假設分析的結果自己帶 `hypothetical: true`，就是在**資料層**防止這種誤解，而不是靠 LLM 記得。

> 想一想：把兩個合併成 `predict(machine_id=None, readings=None)` 為什麼比較糟？（提示：兩個參數互斥，LLM 要自己推理「這次該填哪個」，填錯時沒有任何訊號告訴它。）

### 1.3　資料怎麼流動（`predict_machine_risk`）

跟著 `machine_risk()` 走一遍：

```
predict_machine_risk(machine_id=3, last_n=10)
 ① SDK 先驗證參數（超出 1–10 / 1–50 的呼叫根本進不到下面的程式）
 ② fetch_readings()          用唯讀帳號，固定 SQL ＋ 參數綁定，撈最新 10 筆
 ③ call_predict()            一次 POST /predict，10 筆一起送（不是 10 次請求）
 ④ 整理摘要                  latest／max／mean／flagged／threshold／model_version
 ⑤ 寫一行 JSON 到 logs/predict_machine_risk.log
```

三個值得停下來想的設計：

**(a) 為什麼不在 MCP server 載入模型？**（D32）
模型只由 API 一個地方載入。換模型只要重跑 `ml.select` 並重啟 API；每次預測都進 `prediction_logs`（監控看得到）；MCP server 也不必裝跟模型同版本的 scikit-learn（ADR-008：模型只在同版本載得起來）。代價是多一跳 HTTP，API 沒開就不能用——所以才有 1.4。

**(b) 為什麼撈讀值的 SQL 是寫死的？**
`query_sql` 讓 LLM 寫 SQL，所以需要五層防線。這裡 LLM 只能給兩個**已驗證的整數**，SQL 本身不是它寫的，沒有注入空間。這是「**能不給 LLM 自由，就不要給**」：自由度越低，要防守的面越小。

**(c) 為什麼摘要要以 `latest` 為主，還附 `max`、`flagged`？**
「現在風險高嗎？」問的是現況，所以主角是最新一筆。但單筆機率會跳動，所以多附「最近 10 筆有幾筆超過門檻」，讓 LLM 能說：「最新一筆 0.12 低於門檻，但最近 10 筆有 2 筆超過」。

### 1.4　失敗也要「說人話」

`call_predict()`（`mcp_server/predict_api.py`）把各種失敗翻成 LLM 可以轉述的句子：

| 狀況 | 回給 LLM 的意思 |
|---|---|
| 連不上 API | 「預測 API 連不上，大概沒啟動，請執行 `docker compose --profile api up -d`」 |
| API 回 503 | 「沒有可用的模型，先跑 `ml.train`、`ml.select`」 |
| API 回 422 | 「API 拒絕了這些讀值：（原因）」 |
| 機台沒資料 | 「ETL 跑過了嗎？」 |

所有失敗都是 `isError: true` 的**結果**，不是例外。差別在於：LLM 看到一段可讀的原因，就能告訴使用者下一步，或改用別的工具（例如改用 `query_sql` 回答歷史故障率）；看到 traceback，它只能說「發生錯誤」。

### 1.5　動手：不用 Claude Desktop，先驗證工具

前提：預測 API 在跑（`docker compose --profile api up -d`），`.env` 有唯讀帳號。

```bash
python -m mcp_server.demo predict_machine_risk predict
```

這支腳本啟動真正的 `python -m mcp_server`，用跟 Claude Desktop 一樣的 MCP 握手去呼叫。你會看到四個案例：現況、假設分析、機台編號超出範圍（被 Schema 擋）、缺欄位（被 Schema 擋並指名缺哪個）。

三個小實驗，每個都會「看見」一個設計：

1. **關掉 API 再跑一次**：`docker compose stop api`。預期兩個工具都回「預測 API 連不上……請啟動」，而不是崩潰。
2. **看日誌**：`tail -n 3 logs/predict_machine_risk.log`。每行是一次呼叫的 JSON（參數、耗時、機率、是否出錯）。日後 LLM 選錯工具，看這裡就知道。
3. **對照兩個工具的結果**：用 `predict_machine_risk(3)` 取得最新一筆讀值，再把其中 `tool_wear_min` 改成 0 呼叫 `predict`。比較兩個機率，這就是「換新刀具後風險降多少」的假設分析。

### 1.6　自我檢查題

1. 使用者說「扭力 60、轉速 1300 會怎樣？」只給兩個欄位，`predict` 會發生什麼事？LLM 應該怎麼做？
   答：缺的 4 個欄位會被 Schema 擋下，錯誤指名欄位（如 `readings.0.air_temp_k Field required`）。工具說明教 LLM：其他欄位拿某台機器的最新讀值（先 `query_sql` 或 `predict_machine_risk`）或問使用者，**並在回答時說出假設了哪些值**。工具不自己補值，因為補什麼都是在替使用者做假設，而且會被當成工具的結論。
2. `machine_id` 的範圍檢查為什麼放在簽名的 `Field(ge=1, le=10)`，不寫成函式裡的 `if`？
   答：放在簽名裡，LLM **呼叫之前**就看得到上下限；函式裡的 `if` 只能在它填錯之後才補救。一份定義同時是「給 LLM 的說明、執行前的驗證」，少一段要測的程式。
3. `predict` 的假設讀值也會寫進 `prediction_logs`。這對誰有影響？
   答：影響 `/metrics` 的漂移指標：人造讀值會混進視窗，PSI 可能被拉高、看起來像漂移。MVP 先接受並記錄；正解是 API 加來源欄位，`/metrics` 只算真實流量。（`docs/interview-notes.md` M3-5）

---

## 第 2 章　票 15：`search_sop`——檢索一定找得到東西，所以要會說「不知道」

### 2.1　RAG 的兩步，以及其中一步的陷阱

RAG = 先**檢索**，再**生成**。

- 檢索：把問題變成向量，在 Qdrant 找最相似的段落。
- 生成：LLM 根據這些段落寫答案。

陷阱在第一步：向量檢索的本質是「找**最近**的 k 個」，不是「找**相關**的」。問「員工餐廳午餐吃什麼」，它照樣回 5 段 SOP，而且其中一定有一段「最高分」。如果把這 5 段交給 LLM，它很容易看到「有點關係」就硬湊出一個像樣、還附引用的答案——**比直接說不知道更危險，因為它看起來有根據**。

**類比**：圖書館員。你問「怎麼修腳踏車」，館裡只有烹飪書和電子學。壞館員說：「最接近的是《電路維修》第 3 章」；好館員說：「館裡沒有這方面的書」。

### 2.2　三道防線

`mcp_server/search_sop.py` 在 LLM 看到任何東西之前就做了三件事：

| 防線 | 位置 | 做什麼 |
|---|---|---|
| ① 輸入端：相似度門檻 | `SopIndex.search(..., min_score=settings.rag.sop_min_score)` | 分數低於 `.env` 的 `SOP_MIN_SCORE` 的段落直接丟掉 |
| ② 生成端：要求引用 | `DESCRIPTION` 的 `When answering`、結果裡的 `instruction`、`cite_as` | 只根據段落回答；每點引用 `doc_id` 與章節；`cite_as` 是現成的 `DRL-001〈異常處理〉`，LLM 不用自己組 |
| ③ 空結果的語意 | `data["message"]` | `found: 0` ＋「SOP 沒涵蓋，直說，不要用一般知識冒充」 |

注意第③點：空結果**不是** `isError`。「SOP 沒有這個」是正確且有用的答案；若標成錯誤，LLM 會以為系統壞了而重試或道歉。

### 2.3　門檻的數字從哪來

`SOP_MIN_SCORE` 不是憑感覺填 0.7。分數（餘弦相似度）是**相對**的：同一個模型，相關段落可能 0.71–0.75，而「跟 PCB 有關但 SOP 沒寫」的問題也可能拿 0.6 幾。所以票 12 用一組已知答案的題目去量：

- 正例：取「正確文件的最佳分數」
- 負例：取「無關問題的最高分」
- 在保留至少 95% 正例的前提下，選能拒絕最多負例的門檻，取中點

指令是 `python -m rag.evaluate`（見 README 第 14 步）。兩個要記住的後果：

- **門檻只對「一個 embedding 模型＋一種切塊方式」有效**，換任何一個都要重新校正。
- **高門檻不等於安全**：拒絕無關問題變多，也會漏掉真正的答案（使用者口語、錯字時分數偏低）。這跟 M2 的「成本法選門檻」（`docs/interview-notes.md` M2-2）是同一件事：先想哪種錯比較貴，再用資料選點。這裡偏向保留答案，因為漏掉一份真實存在的 SOP，現場就不再信任工具。

### 2.4　其他細節，各有一個理由

- **回原文，不回摘要**：摘要交給 LLM，引用才對得回原文。工具只去掉 `<文件> > <章節>` 那一行前綴（另放在 `section_path`）。
- **過濾條件用 `enum`，說明寫「不確定就不要用」**：`process`、`related_failure` 在 Schema 裡是合法值清單；但 LLM 若把「主軸過熱」硬加上 `related_failure: TWF`，答案（標的是 HDF）會被濾掉。所以說明要它不確定就別用，空結果時訊息也提示「拿掉過濾再試」。
- **索引第一次呼叫才打開**（`_LazyIndex`）：建立 `SopIndex` 只是建 client、不連線。Claude Desktop 啟動 server 時 Qdrant 可能還沒開；晚點開了，下一次呼叫就成功（有測試：`test_an_index_that_cannot_be_opened_is_retried_on_the_next_call`）。
- **設定不完整也要看得見**：`SOP_MIN_SCORE` 留空時工具仍可用，但結果附 `warnings`；用假 embedding 時也警告「分數無意義」。寧可吵，不要靜悄悄回傳垃圾。
- **設定錯誤只讓這個工具失效**：`SOP_MIN_SCORE=high` 這種錯誤，只有 `search_sop` 回錯誤，其他三個工具照常（Claude Desktop 對「server 起不來」只會顯示很少的訊息，所以不讓它整個起不來）。

### 2.5　動手：看見門檻在作用

前提：`docker compose --profile rag up -d`、`python -m rag.index` 已完成，`.env` 的 `SOP_MIN_SCORE` 已填。

```bash
python -m mcp_server.demo search_sop
```

預期：[5]「鑽孔斷針」`found 5`，第 1 名是 `DRL-001〈異常處理〉`；[7]「員工餐廳午餐」`found 0`。

三個小實驗：

1. **把 `SOP_MIN_SCORE` 清空再跑**：[7] 會變成回 5 段，並附 `warnings`。你親眼看到「沒有門檻的 RAG」會做什麼。
2. **把 `SOP_MIN_SCORE` 調得很高（例如 0.95）**：連「鑽孔斷針」也回 `found 0`。這就是「過度保守」的代價。
3. **看日誌**：`tail -n 2 logs/search_sop.log`。每次呼叫記了問題、過濾條件、門檻、命中的 `doc_id`／章節／分數；之後要重新校正門檻，這是現成的真實問題樣本。

### 2.6　自我檢查題

1. 為什麼門檻要在**工具裡**套用，而不是把 5 段都給 LLM、請它自己判斷相關性？
   答：LLM 傾向把看得到的材料用上；「夠不夠相關」變成一個可校正、可測試的數字，才能被評估與回歸測試。且「擋在工具裡」讓 LLM 根本看不到不相關的段落，也就不會引用到。
2. 把 embedding 從 granite 換成別的模型，`SOP_MIN_SCORE` 可以沿用嗎？
   答：不行。要重建索引並用 `python -m rag.evaluate` 對新模型重新校正。
3. 使用者問的事 SOP 只講到一半，工具怎麼回？
   答：門檻是逐段判斷，部分相關且過門檻的段落會回傳；LLM 被要求只根據段落回答並說明沒涵蓋的部分。這也是要回原文的原因：它才看得出段落講了什麼、沒講什麼。

---

## 第 3 章　票 16：MVP 交付——把四個工具串起來，再讓陌生人跑得起來

> 票 16 已完成（PR #19）。本章原本是動手前的導讀，這裡補上實際結果：2026-12-10 的真實問答在第 1 輪用了 `query_sql` 與 `search_sop`，**沒有**主動看目前風險，追問後才呼叫 `predict_machine_risk`；追問回答裡有一處把 EQP-003〈異常處理〉的兩列條件混在一起。細節與五點檢核見 `docs/demo/cross-tool-qa.md`。

票 16 有兩半，性質完全不同：**一半驗證行為，一半驗證文件**。

### 3.1　上半：跨工具問答（Agent 行為驗收）

驗收題目：在 Claude Desktop 問「3 號機良率下降，可能是什麼原因？」

**先看懂這個題目為什麼可行。** ADR-003 在模擬資料裡埋了一個情境：故障從第 4 天起逐漸偏向 3 號機（機率 0 → 0.4）。所以資料庫裡真的有「3 號機後段故障變多」這件事可以被查出來。這也是為什麼它能串起三個工具：

| 步驟 | LLM 該做的事 | 用哪個工具 | 在回答什麼 |
|---|---|---|---|
| ① 確認現象 | 比較 3 號機前後段的故障率 | `query_sql` | 「是不是真的變差了？」 |
| ② 看現況與機制 | 取 3 號機最新讀值，看風險與是哪些讀值偏高 | `predict_machine_risk` | 「現在還在危險嗎？」 |
| ③ 找處置依據 | 依故障類型查對應 SOP | `search_sop` | 「現場該怎麼做？」 |
| ④ 彙整 | 寫出有數據、有引用、註明模擬的答案 | （LLM 自己） | |

**三個容易被忽略的地方：**

1. **資料庫裡沒有「良率」這個欄位。** 它只有 `machine_failure`（0/1）。LLM 必須自己把「良率下降」對應成「故障率上升」，而且好的回答會說明這個對應。驗收時要看它有沒有悄悄換掉使用者的詞。
2. **「時間」是模擬的。** `reading_ts` 從 2026-10-01 起每筆間隔 1 分鐘，所以「最近」要用 `MAX(reading_ts)` 往回算，不是 `NOW()`（`query_sql` 的說明已寫明）。回答裡也應該標註 `machine_id`、`reading_ts` 是模擬欄位（ADR-003、`SIMULATED_NOTE`）。
3. **工具之間的銜接是 LLM 的推理，不是程式碼。** 沒有任何一行程式規定「先 `query_sql` 再 `search_sop`」。這代表同一個問題換個問法，工具順序可能不同——這是 Agent 的本質，也是驗收只能「保存逐字稿或截圖」、無法寫成單元測試的原因。

**工具呼叫循環**（M4 票 18 要自己寫的就是這個）：

```
使用者問題 ─► LLM ─► tool_use(query_sql, {...}) ─► server 執行 ─► tool_result
                ▲                                                    │
                └─────────── 把結果加進對話，再問 LLM 一次 ◄─────────┘
   重複，直到 LLM 不再要求工具，直接輸出最終答案
```

現在這個循環由 Claude Desktop 代勞。你在票 16 觀察到的，就是 M4 之後要自己實作的行為。

**驗收時的檢查清單**（供你判斷這份逐字稿「算不算成功」）：

- [ ] 至少用到 `query_sql`、`predict_machine_risk`、`search_sop` 三種工具
- [ ] 結論的每個數字都能在工具結果裡找到（沒有憑空的數字）
- [ ] SOP 的內容有引用 `doc_id` 與章節，而且 `doc_id` 真的出現在 `search_sop` 的結果裡
- [ ] 提到 `predict_machine_risk` 的門檻是成本法（偏低、會多抓），「超過」代表去檢查而非一定會壞
- [ ] 說明了 `machine_id`／`reading_ts` 是模擬的
- [ ] 如果 SOP 沒涵蓋某件事，它直接說沒有，而不是補一般知識
- [ ] 逐字稿裡有失敗或繞路的地方時，如實保存，不要只挑漂亮的那次

> 一個值得想的點：這個問題的回答**會不會因為資料是合成的而變得太「完美」**？是的——故障本來就是規則產生的，所以 LLM 很容易講出一個乾淨的因果故事（例如「溫差小又轉速低 → HDF」）。這是 EXP 文件一再強調的偏樂觀（D15），驗收和面試時都要主動說出來。

### 3.2　下半：README（文件驗收）

票 16 的第二個驗收是**「讓陌生人在乾淨環境照著跑完整條流程」**。這跟「我自己跑得起來」是兩回事：作者的機器上有一堆自己忘了的狀態（裝過的套件、舊的 `.env`、已經下載好的資料與模型）。

README 很長（從第 1 步到第 15 步各自完整）。票 16 的工作不是再加內容，而是（已完成，開頭有架構圖與〈從零開始：完整流程總覽〉表）：

| 要做的事 | 為什麼 |
|---|---|
| 架構圖（一張，從資料到 LLM） | 讀者先要有全貌，才看得懂後面 15 個步驟 |
| 一條「從零開始」的主線：資料下載 → ETL → 訓練 → API → 索引 → MCP | 現有 README 是按「里程碑」寫的；陌生人要的是「照順序做就會通」 |
| 模擬欄位聲明放在顯眼處 | `machine_id`、`reading_ts` 是我們加的（ADR-003），這是誠信問題，不能藏在深處 |
| 實際在乾淨環境走一遍 | 能抓到「作者機器才有」的隱性依賴；做不到就要在文件裡誠實標示未驗證 |

> 本專案有一條硬性限制：Claude 在雲端寫程式，**碰不到你的電腦和服務**。所以「乾淨環境完整重跑」只能由你在本機（WSL2）執行；尚未做到的是請一個沒看過專案的人從零跑一次；Claude 能做的是把步驟寫成可複製的指令，並確認每個指令對應的檔案與參數都存在。

### 3.3　公開前檢查（D42）

D42 決定：MVP 完成時才公開、授權 MIT，公開前由 Claude 列出所有 commit 供你檢查。這一步的重點是：**git 歷史不會忘**。就算最新版已經刪掉某個密碼，它仍然在舊 commit 裡，公開 repo 等於公開整段歷史。所以檢查的是「全部 commit」，而不只是最新的檔案：

- 掃描歷史裡有沒有 `.env`、金鑰、連線字串、真實姓名或信箱
- 確認 `.env.example` 只有假值（CLAUDE.md 規定）
- 確認 `data/raw/`、`models/`、向量庫目錄沒進過 git
- 加入 MIT 授權，並確認資料集的授權與引用已寫進 `docs/data-sources.md`（「未討論的假設」第 2 項：AI4I 的 CC BY 4.0 還等你在 UCI 頁面確認）

最後這項是**只有你能做**的事，列在票 16 前要先處理。

### 3.4　自我檢查題

1. 為什麼跨工具問答只能「保存逐字稿」，沒辦法寫成自動化測試？
   答：工具的選擇與順序是 LLM 每次現場推理的結果，具有非確定性；能自動測的是每個工具各自的行為（票 13–15 的單元測試，用假 API、記憶體 Qdrant）。端到端的 Agent 行為需要人（或之後 M4 的成效追蹤，票 19）來評估。
2. 「3 號機良率下降」這個問題裡，哪一個詞會讓 LLM 掉進陷阱？
   答：「良率」。資料庫沒有這個欄位，只有 `machine_failure`；好的回答要明說自己把它對應成故障率。「最近」也是：資料時間是模擬的，要以資料內最大時間往回算。
3. 為什麼公開前要檢查「所有 commit」，而不是只看最新的檔案？
   答：git 歷史保存每一版。曾經提交過又刪掉的祕密仍可從舊 commit 取回；要真正清除只能改寫歷史（且已公開就難以收回），所以必須在公開**之前**檢查。
4. README 的「從零開始」主線，跟現在按里程碑排列的結構，差別是什麼？
   答：里程碑結構是作者的開發順序（每一步完整說明為什麼），主線是讀者的執行順序（照著做就能跑通）。兩者可以並存：主線簡短、每步連到詳細說明。

---

## 附錄：三張票的對照

| | 票 14 | 票 15 | 票 16 |
|---|---|---|---|
| 核心觀念 | 工具介面＝寫給 LLM 的說明書 | RAG 要會說「不知道」 | Agent 的行為驗收＆讓陌生人跑得起來 |
| 最重要的一個設計 | 拆成「現況」與「假設」兩個工具，互相指路 | 門檻在工具內套用，空結果是答案不是錯誤 | 用逐字稿驗證非確定性行為；歷史也要檢查 |
| 失敗時 | 回可轉述的原因（API 沒開、沒模型） | 回可讀的錯誤；`found: 0` 另有語意 | 如實保存失敗與繞路 |
| 主要程式 | `mcp_server/predict_tools.py`、`predict_api.py`、`machine_readings.py` | `mcp_server/search_sop.py`、`rag/store.py` | `README.md`（程式幾乎不動） |
| 測試 | `tests/unit/test_mcp_predict_tools.py`（假 API、斷線） | `tests/unit/test_mcp_search_sop.py`（記憶體 Qdrant、假 embedding） | 人工驗收＋乾淨環境重跑 |
| 驗證指令 | `python -m mcp_server.demo predict_machine_risk predict` | `python -m mcp_server.demo search_sop` | Claude Desktop 實問 |
