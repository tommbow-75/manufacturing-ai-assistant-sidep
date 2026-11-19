# 11: 檢索評估與 embedding 選定

**Branch:** feat/v0.3.2-retrieval-evaluation
**Blocked by:** 10 SOP 向量索引與檢索
**Blocks:** 14 MCP search_sop 工具、21 選做 SOP 與困難題擴充
**Status:** todo
**學習目標:** 檢索評估指標 Hit@k 與 MRR，以及用數據（而不是感覺）選模型、定門檻。

**What to build:** 擁有者執行評估指令，20 題（直接 6、口語改寫 6、現象 5、困難 3）跑完後得到 Hit@1、Hit@3、MRR 比較表：標題切塊 vs 固定長度切塊、`granite-embedding` vs `snowflake-arctic-embed2`（查證通過才納入）、選做的 Voyage AI 雲端對照。結果寫進文件，選定主力 embedding 與 `search_sop` 的最低相似度門檻，並列出答錯的題目與失敗原因分類。

- [ ] 題組初稿由 Claude 產出，口語題由擁有者改寫（D29）
- [ ] 標準答案以 `doc_id` 為主，附應命中的章節
- [ ] 指標計算有單元測試（用手算的小例子驗證）
- [ ] 比較表與失敗分析（例如：用詞落差、相似文件混淆、切塊切斷語意）
- [ ] 從正例與負例的分數分佈校正最低門檻，說明決定方式（D33）
- [ ] Voyage 對照為選做；需要 API key 時只放環境變數，相關測試自動略過
- [ ] 實作時深入講解 Hit@k、MRR 與門檻校正，附自我檢查題
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
