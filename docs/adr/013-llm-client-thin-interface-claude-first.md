---
status : Accepted
---

## Context
M4 要自己寫一個 LLM client，展示工具呼叫循環，並比較地端推論的表現。地端的非中國模型（Llama 3.1、TAIDE、Mistral Nemo）在工具呼叫和繁中品質上的表現還不確定。Claude API 品質穩定，但會產生費用。決策原則上不使用 LangChain 這類大型框架。

## Decision
第一步，client 先接 Claude Sonnet 5.5 API（`claude-sonnet-5-5`），工具呼叫的循環自己寫，用薄介面加 `.env` 切換供應商。第二步，換成地端非中國模型跑 benchmark，以 Claude 當品質上限（D40）。

## Consequences
- 正面：先用穩定的模型把循環做對，再隔離「模型能力」這個變數；薄介面讓換供應商不用改業務邏輯；benchmark 有明確的品質上限可以對照。
- 負面：Claude API 會產生費用；要自己處理各供應商工具呼叫格式的差異。
- 📍 檢查點：實作到 M4 client 時，重新確認是否使用 Claude API。備案是改用 Qwen 加 bge-m3，但這會推翻 ADR-001，屆時要新增 ADR 並將被推翻的 ADR 標為 Superseded。
