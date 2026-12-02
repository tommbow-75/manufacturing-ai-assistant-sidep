# 資料來源（Data Sources）

本專案**只使用公開資料集**與自行撰寫的虛構 SOP，不含任何公司內部資料。
原始檔放在 `data/raw/`，不進 git，請依下列步驟自行下載。

## 1. AI4I 2020 Predictive Maintenance Dataset

| 項目 | 內容 |
|---|---|
| 提供者 | UCI Machine Learning Repository（資料集編號 601） |
| 頁面 | https://archive.ics.uci.edu/dataset/601/ai4i+2020+predictive+maintenance+dataset |
| 原作者 | Stephan Matzka（HTW Berlin） |
| 性質 | **合成資料**（synthetic），模擬真實工業機台的感測與故障情境 |
| 授權 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)（2026-11-23 於 UCI 頁面確認）：可自由使用與修改，條件是標示出處 |
| 引用 | AI4I 2020 Predictive Maintenance Dataset [Dataset]. (2020). UCI Machine Learning Repository. https://doi.org/10.24432/C5HS5C. |
| 下載日期 | 2026-11-15 |
| 本地路徑 | `data/raw/ai4i2020.csv` |

### 下載步驟（WSL2）

```bash
mkdir -p data/raw && cd data/raw
curl -L -o ai4i2020.zip "https://archive.ics.uci.edu/static/public/601/ai4i+2020+predictive+maintenance+dataset.zip"
unzip ai4i2020.zip
```

若 `curl` 取得的不是 zip（網址變動），改用瀏覽器在資料集頁面按 DOWNLOAD，再複製到 `data/raw/`。
Ubuntu 若沒有 `unzip`：`sudo apt install -y unzip`。

### 驗證

```bash
wc -l data/raw/ai4i2020.csv   # 預期 10001（含標題列）
```

### 欄位（14 欄、10,000 筆）

| 原始欄位 | 型別 | 說明 |
|---|---|---|
| `UDI` | int | 流水號 1–10000，唯一 |
| `Product ID` | str | 如 `M14860`，首字母為品質等級 + 序號 |
| `Type` | str | 品質等級 L / M / H |
| `Air temperature [K]` | float | 環境溫度（K） |
| `Process temperature [K]` | float | 製程溫度（K） |
| `Rotational speed [rpm]` | int | 轉速 |
| `Torque [Nm]` | float | 扭力 |
| `Tool wear [min]` | int | 刀具累積使用時間 |
| `Machine failure` | 0/1 | 是否故障（預測目標，約 3.4% 為 1） |
| `TWF` / `HDF` / `PWF` / `OSF` / `RNF` | 0/1 | 故障模式：刀具磨耗／散熱／功率／過負荷／隨機 |

### 使用上的限制（面試時要能說明）

- 資料為合成資料，**沒有機台編號與時間戳記**；本專案的 `machine_id`、時間欄位為**模擬衍生欄位**，規則記錄於 `docs/schema.md`。
- `RNF`（隨機故障）不一定伴隨 `Machine failure = 1`，清洗時需注意標籤一致性。

## 2. SECOM（規劃中，M2）

UCI 半導體製程資料集，待 M2 加入時補齊本段。

## 3. 虛構 SOP 文件（M3）

| 項目 | 內容 |
|---|---|
| 位置 | `data/sop/<doc_id>.md`（進 git）；範本 `data/sop/_template.md`；格式見 [`docs/sop-format.md`](sop-format.md) |
| 性質 | **全部為虛構內容**，情境是 PCB／電子製造現場的機台維護；不含任何真實公司名稱、製程參數、客戶或機密資訊 |
| 撰寫者 | 5 份 MVP 文件（DRL-001、EQP-001、EQP-002、EQP-003、QA-001）的**草稿由 Claude 撰寫**（2026-11-26，ticket 10）。擁有者決定由 Claude 寫完整草稿、再由擁有者依自身 PCB 製程經驗修改，偏離 D28 原本「Claude 出骨架、擁有者填內容」的分工 |
| 審閱狀態 | **待擁有者審閱**：每份文件的 YAML 為 `status: draft`、`author: claude-draft`，正文開頭也標示「草稿」。擁有者審閱、修改並確認不含真實公司的參數後，改成 `status: reviewed`（未討論的假設 8） |
| 授權 | 本專案自行撰寫，隨專案授權（D42：MIT） |

### 數值來源

SOP 中的數字只來自三種來源，不採用任何真實設備或公司的規格：

1. **AI4I 2020 的合成規則**（本文件第 1 節的資料集，規則見 `docs/ai4i-data-guide.html`）：TWF 刀具磨耗約 200～240 分鐘；HDF 溫差 < 8.6 K 且轉速 < 1,380 rpm；PWF 功率 < 3,500 W 或 > 9,000 W；OSF 磨耗 × 扭力 > 11,000／12,000／13,000 min·Nm（品質等級 L／M／H）；RNF 約 0.1%。另引用真實資料的統計（例如 TWF 發生在 198～253 分鐘、19 筆 RNF 中 18 筆 Machine failure 為 0）。
2. **本專案自己的設定**：成本法門檻（漏報：誤報＝10:1）、SPC ±3σ 與前 3 天基準期、功率規格 3,500～9,000 W、Cpk 判讀（≥ 1.33 足夠、1.0～1.33 勉強、< 1.0 不足），以及儀表板以模擬資料算出的數字（例如 3 號機管制界限 3,114.0～9,349.6 W、Cpk 0.876 → 0.761）。
3. **示範值**：巡檢頻率、預警值、通報時限等一般性數字，文件中都標「示範值」。

表單編號（例如 F-DRL-001-01）與角色名稱也是虛構的示範。

### 檢索評估題組

`data/eval/retrieval_questions.yaml`（ticket 12，進 git）：依上述 5 份 SOP 草稿出題的 20 題評估題與 8 題負例，**由 Claude 撰寫初稿**（2026-11-30）；6 題口語題標 `needs_owner_rewrite: true`，待擁有者改寫成現場說法。全部為自行撰寫，不含真實公司資訊，隨專案授權（D42：MIT）。
