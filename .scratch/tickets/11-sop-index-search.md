# 11: SOP 向量索引與檢索

**Branch:** feat/v0.3.1-sop-index-search
**Blocked by:** 10 SOP 範本、MVP 文件與格式檢查器
**Status:** done
**學習目標:** embedding、餘弦相似度與切塊策略的取捨。

**What to build:** 用 `docker compose` 啟動 Qdrant 與 Ollama 後，擁有者執行索引指令：SOP 依 `##` 標題切塊，超過約 500 字再細切、相鄰段落重疊約 80 字、每段開頭補上「文件名稱 > 章節名稱」，轉成向量後存進 Qdrant；重跑索引不會產生重複段落。檢索指令輸入中文問題，回傳最相關的段落、`doc_id`、章節路徑與相似度分數。檢索對外只有「問題＋可選過濾條件 → 排序後的段落」一個介面，切塊、embedding 供應方、向量庫都藏在後面。

- [x] 實作前查證並記錄（D24、ADR-010）：Ollama 上的實際模型名稱、繁中初步表現、arctic 的基底權重來源、BAAI 是否在美國實體清單上（`docs/embedding-research.md`；雲端打不開原始頁面，內容來自搜尋摘錄，待擁有者點開連結確認；繁中實測表現待 ticket 12）
- [x] Qdrant 與 Ollama 加入 docker-compose（D23、ADR-009）（`rag` profile；CPU 版 `docker-compose.cpu.yml` 已在雲端啟動驗證；GPU 版待擁有者：雲端沒有 GPU）
- [x] 切塊單元測試；同時實作固定長度切塊，供評估當對照（D25）
- [x] 檢索單元測試用 Qdrant 記憶體模式與決定性的假 embedding，不需要 Ollama
- [x] 重新索引冪等：內容沒變不重複寫入；文件刪改後舊段落會被清除
- [x] embedding 供應方放在薄介面後面，D24／D40 檢查點若改模型只需改設定（真實模型 `granite-embedding:278m` 的索引與檢索待擁有者本機執行：雲端無法下載模型）
- [x] 實作時深入講解 embedding、餘弦相似度、切塊取捨（白話、類比、實例、自我檢查題）
- [x] 面試筆記補上本模組的設計取捨與 3 個追問
