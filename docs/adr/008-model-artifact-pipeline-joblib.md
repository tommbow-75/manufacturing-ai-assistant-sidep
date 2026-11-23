---
status : Accepted
---

## Context
模型要被 FastAPI 載入並提供服務。如果前處理（衍生特徵、one-hot、標準化）在訓練和服務端各寫一份，很容易出現訓練與服務不一致的問題。可選的做法有：scikit-learn Pipeline 加 joblib、MLflow、存進資料庫。專案只有一個人開發，模型版本數量少。

## Decision
把前處理和模型包成同一個 scikit-learn Pipeline，用 joblib 存成檔案，另外附一份 JSON 中繼資料（版本、門檻、指標、特徵清單），放在 `models/`，不進 git（D19）。

## Consequences
- 正面：前處理和模型綁在一起，杜絕訓練與服務不一致；不需要多架一個服務，容易解釋。
- 負面：沒有實驗追蹤介面，版本比較要靠 `docs/experiments.md` 手動記錄；joblib 檔案和 scikit-learn 版本綁定，升級套件時要重新訓練；不能 pickle 自訂的 lambda。
