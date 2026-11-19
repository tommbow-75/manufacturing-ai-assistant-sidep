# 09: SOP 範本與 MVP 文件

**Branch:** feat/v0.3.0-sop-documents
**Blocked by:** 01 專案骨架、測試分層與 CI
**Blocks:** 10 SOP 向量索引與檢索
**Status:** todo
**學習目標:** 結構化文件（front matter＋固定章節）如何讓後續的切塊、過濾和引用變簡單。

**What to build:** 擁有者拿到 SOP 範本與 5 份 MVP SOP 骨架（DRL-001、EQP-001、EQP-002、EQP-003、QA-001），依自己的 PCB 製程經驗填入內容。一個格式檢查器驗證每份文件：YAML 欄位（`doc_id`、`title`、`process`、`related_failures`、`version`）齊全、正文 7 個章節齊全、「異常處理」是「現象 → 可能原因 → 處置方式」的表格、`related_failures` 只能填五種故障模式。

- [ ] Claude 依 D26 產出範本與 5 份骨架，主題對應 D27
- [ ] 擁有者完成 5 份內容（D28）
- [ ] 格式檢查器與單元測試，包含刻意格式錯誤的樣本
- [ ] 擁有者確認不含任何真實公司的製程參數（未討論的假設 8）；資料來源文件註明 SOP 為虛構
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
