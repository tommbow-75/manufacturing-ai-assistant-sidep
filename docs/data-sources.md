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

## 3. 虛構 SOP 文件（規劃中，M3）

`data/sop/` 下的文件由專案擁有者依 PCB 製程經驗自行撰寫，內容為虛構，不含任何真實公司的製程參數或客戶資訊。
