# 20: 地端 LLM 與 benchmark

**Branch:** feat/v0.4.3-ollama-llm-benchmark
**Blocked by:** 19 對話紀錄與成效追蹤（MongoDB）
**Status:** todo
**學習目標:** 地端推論的取捨：模型大小、量化程度、硬體與品質之間的權衡。

**What to build:** 擁有者在環境變數把供應商切到 Ollama，同一個 client 就改用地端模型回答。執行 benchmark 指令會跑完 D40 的矩陣，產出地端 LLM benchmark 文件：繁中在地化（Llama 3.1 8B vs Llama-3.1-TAIDE 8B）、模型大小（Mistral Nemo 12B）、量化程度（Q4 vs Q8）、硬體（GPU vs CPU）、品質上限（Claude）。

- [ ] 實作前查證並記錄：TAIDE 在 Ollama 上能否使用與呼叫工具、Gemma 3 是否支援工具呼叫、各模型授權條款；全部為非中國模型（ADR-001）
- [ ] 確認家用電腦的系統記憶體、NVIDIA 驅動與 Docker Desktop／Ollama 對 RTX 5060 Ti 的支援（未討論的假設 4、5）
- [ ] Ollama 供應商實作（薄介面的第二個實作）
- [ ] 量測 VRAM、第一個字的等待時間、每秒 token 數、10 題工具呼叫成功率（由 19 號票的紀錄計算）、繁中品質
- [ ] 繁中品質的評分方式寫清楚，可重現
- [ ] Ollama 的 compose 設定補上 GPU 版與 CPU 版，CPU 對照組用同一台電腦（D38、D39）
- [ ] vLLM 批次處理與 KV cache 的概念寫進面試筆記
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
