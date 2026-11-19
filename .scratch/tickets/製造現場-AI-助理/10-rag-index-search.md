# 10: SOP 向量索引與檢索

**Branch:** feat/v0.3.1-rag-index-search
**Blocked by:** 09 SOP 範本與 MVP 文件
**Blocks:** 11 檢索評估與 embedding 選定
**Status:** todo
**學習目標:** embedding 與向量相似度；切塊大小、重疊與標題前綴的取捨。

**What to build:** 用 `docker compose` 啟動 Qdrant 與 Ollama（開 GPU，另附 CPU 版設定）後，擁有者執行索引指令：SOP 依 `##` 標題切塊，超過約 500 字再細切、相鄰段落重疊約 80 字、每段開頭補上「文件名稱 > 章節名稱」，經 Ollama 的 `granite-embedding` 多語言版轉成向量後存進 Qdrant；重跑索引不會產生重複段落。檢索指令輸入中文問題，回傳前 k 段文字、`doc_id`、章節路徑與相似度分數，可用 `related_failure`、`process` 過濾。

- [ ] 實作前查證並記錄（D24）：Ollama 上的實際模型名稱、繁中初步表現、arctic 的基底權重來源、BAAI 是否在美國實體清單上
- [ ] 確認 RTX 5060 Ti 的驅動、Docker Desktop、Ollama 版本支援 GPU（未討論的假設 5）；記錄系統記憶體大小並評估 profiles 分組（未討論的假設 4）
- [ ] Ollama 進 docker-compose：GPU 版、CPU 版、profiles 分組、README 清理步驟（D39）
- [ ] 切塊單元測試；同時實作固定長度切塊，供評估當對照（D25）
- [ ] 檢索單元測試用 Qdrant 記憶體模式與決定性的假 embedding，不需要 Ollama（D23）
- [ ] 重新索引冪等：內容沒變不重複寫入；文件刪改後舊段落會被清除
- [ ] embedding 供應方放在薄介面後面，D24／D40 檢查點若改模型只需改設定
- [ ] 實作時深入講解 embedding、餘弦相似度、切塊取捨（白話、類比、實例、自我檢查題）
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
