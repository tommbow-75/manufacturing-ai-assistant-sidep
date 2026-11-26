# 10: SOP 範本、MVP 文件與格式檢查器

**Branch:** feat/v0.3.0-sop-template-checker
**Blocked by:** 00 專案骨架、測試分層與 CI（done）
**Status:** done
**學習目標:** 為檢索而設計的文件結構：固定格式的 metadata 與章節，如何讓之後的切塊和過濾變簡單。

**What to build:** 擁有者拿到 SOP 範本與 5 份 MVP SOP 骨架（DRL-001、EQP-001、EQP-002、EQP-003、QA-001），依自己的 PCB 製程經驗填入內容。執行格式檢查指令，就能知道每份文件是否合格：YAML 欄位（`doc_id`、`title`、`process`、`related_failures`、`version`）齊全、正文 7 個章節齊全、「異常處理」是「現象 → 可能原因 → 處置方式」的表格；不合格時指出是哪份文件、哪個欄位或章節。

- [x] Claude 依 D26 產出範本與 5 份骨架，主題對應 D27（範本 `data/sop/_template.md`；依擁有者決定，5 份寫成完整草稿而非骨架；7 個章節名稱與理由見 `docs/sop-format.md`）
- [ ] 擁有者完成 5 份內容（D28）（Claude 已完成草稿（擁有者決定），待擁有者審閱修改；改完把 `status: draft` 改成 `reviewed` 並重跑 `python -m rag.sop_check data/sop`）
- [x] 格式檢查器與單元測試，包含刻意格式錯誤的樣本（`rag/sop_check.py`、`tests/unit/test_sop_check.py`、`tests/fixtures/sop/BAD-001.md`～`BAD-008.md`）
- [ ] 擁有者確認不含任何真實公司的製程參數（未討論的假設 8）；資料來源文件註明 SOP 為虛構（待擁有者：審閱確認；`docs/data-sources.md` 第 3 節已註明全部虛構、草稿由 Claude 撰寫、數值來源與審閱狀態）
- [x] 面試筆記補上本模組的設計取捨與 3 個追問（`docs/interview-notes.md` M3-1）
