# MVP 跨工具問答紀錄（ticket 16）

這個資料夾保存 MVP 驗收的證據：在 Claude Desktop 問一個需要組合多個 MCP 工具的問題，Claude 查資料、跑預測、查 SOP，最後給出有數據根據、引用 SOP 的回答。

## 要保存什麼

| 檔案 | 內容 |
|---|---|
| `cross-tool-qa.md` | 對話逐字稿（格式見下方範本） |
| `cross-tool-qa-*.png` | 截圖：問題、每個工具呼叫（展開參數與結果）、最後的回答 |

**存檔前先檢查**：截圖和逐字稿裡不能有密碼、API key、真實姓名或 Windows 使用者路徑（例如 `C:\Users\<名字>\`）。這個資料夾的內容會隨 repo 公開。

## 驗收問題

「3 號機良率下降，可能是什麼原因？」

好的回答要包含以下 5 點（`docs/walkthrough.md` 第 15 步〈跨工具問答〉）：

1. 同一時段跨機台比較的故障率數字（`query_sql`）
2. 主要的故障模式與相關讀值（`query_sql`）
3. 目前的風險與門檻（`predict_machine_risk`）
4. 引用 `doc_id` 與章節的 SOP 處置步驟（`search_sop`）
5. 說明 3 號機的情境是刻意設計的模擬資料

## 逐字稿範本（`cross-tool-qa.md`）

```markdown
# 跨工具問答：3 號機良率下降

- 日期：
- Claude Desktop 版本／模型：
- 分支／commit：
- 設定：EMBEDDING_MODEL=granite-embedding:278m、SOP_CHUNKING=fixed、SOP_MIN_SCORE=0.60、模型版本（/health 的 model_version）：

## 問題
3 號機良率下降，可能是什麼原因？

## 工具呼叫（依序）
1. 工具：　　參數：　　結果摘要：
2. …

## Claude 的回答
（完整貼上）

## 檢核
- [ ] 1. 跨機台故障率數字
- [ ] 2. 故障模式與讀值
- [ ] 3. 目前風險與門檻
- [ ] 4. 引用 SOP（doc_id＋章節）
- [ ] 5. 說明模擬情境
- 觀察（Claude 做得好或不好的地方、要調整的工具說明）：
```
