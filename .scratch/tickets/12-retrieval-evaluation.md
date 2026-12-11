# 12: 檢索評估與 embedding 選定

**Branch:** feat/v0.3.2-retrieval-evaluation
**Blocked by:** 11 SOP 向量索引與檢索
**Status:** done
**學習目標:** 用數據做技術選型：Hit@k、MRR 與相似度門檻校正。

**What to build:** 擁有者執行評估指令，20 題（直接 6、口語改寫 6、現象 5、困難 3）跑完後得到 Hit@1、Hit@3、MRR 比較表：標題切塊 vs 固定長度切塊、`granite-embedding` vs `snowflake-arctic-embed2`（查證通過才納入）、選做的 Voyage AI 雲端對照。結果寫進文件，選定主力 embedding 與 `search_sop` 的最低相似度門檻，並列出失敗案例分析。

- [ ] 題組初稿由 Claude 產出，口語題由擁有者改寫（D29）（初稿已完成：`data/eval/retrieval_questions.yaml` 20 題＋負例 8 題，格式檢查 `python -m rag.evaluate --check`；待擁有者：改寫 6 題口語題並把 `needs_owner_rewrite` 改成 false，再重跑評估）
- [x] 標準答案以 `doc_id` 為主，附應命中的章節
- [x] 指標計算有單元測試（用手算的小例子驗證）
- [ ] 比較表與失敗分析（例如：用詞落差、相似文件混淆、切塊切斷語意）（比較表已完成：2026-12-08 擁有者本機用 `granite-embedding:278m` 跑出結果，已寫入 `docs/retrieval-eval.md` 第 3 節；待擁有者：依本機 `reports/retrieval-eval-20261208-221735.md` 的失敗清單填寫第 5 節失敗分析）
- [x] 從正例與負例的分數分佈校正最低門檻，說明決定方式（D33）（決定方式：`rag/calibration.py`、`docs/retrieval-eval.md` 2.3 節。2026-12-08 擁有者本機以 `granite-embedding:278m` 執行：兩種切塊的建議門檻都是 0.60，正例保留 19/20、負例拒絕 3/8，已填入 `.env` 的 `SOP_MIN_SCORE` 與文件第 6 節）
- [ ] Voyage 對照為選做；需要 API key 時只放環境變數，相關測試自動略過（選做，未實作：雲端連不到 Voyage API、沒有 key；`--model voyage:<模型>` 只預留名稱並回報尚未實作；待擁有者：D24 檢查點決定是否要做）
- [x] 實作時深入講解 Hit@k、MRR 與門檻校正，附自我檢查題
- [x] 面試筆記補上本模組的設計取捨與 3 個追問

**備註（ticket 12 完成時）：**
- 主力 embedding 的選定與 📍D24／D40 檢查點：待擁有者本機看完真實比較表後決定（`docs/retrieval-eval.md` 第 6、7 節）。arctic-embed2 依 ADR-001 預設不納入，`--model` 可在檢查點決定後加入。
- token 上限檢查：`python -m rag.token_check`（雲端只以 MockTransport 驗證；待擁有者本機執行並記入文件第 4 節）。
- `SOP_MIN_SCORE` 已加入 `common/config.py`（`RagSettings.sop_min_score`）與 `.env.example`（留空），供 ticket 15 讀取。
