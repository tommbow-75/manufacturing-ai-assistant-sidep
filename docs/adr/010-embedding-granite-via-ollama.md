---
status : Accepted
---

## Context
RAG 需要支援繁體中文的 embedding 模型。最常見的選擇 bge-m3 來自中國的 BAAI，違反 ADR-001。候選的非中國模型有 IBM `granite-embedding` 多語言版、`snowflake-arctic-embed2`（基底權重的來源待查證），以及雲端的 Voyage AI。各模型的繁中檢索表現沒有可靠的公開數據，必須自己評估。

## Decision
暫定以 `granite-embedding` 多語言版為主力，透過 Ollama 在地端執行；最後由 D29 的 20 題檢索評估題組選定（D24）。

## Consequences
- 正面：符合不用中國模型的原則；地端執行，資料不出廠；選擇有評估數據支撐。
- 負面：繁中表現可能不如 bge-m3；要查證 Ollama 上的實際模型名稱和 arctic 的基底權重。
- 📍 檢查點：跟 ADR-013 一起，在 M4 重新確認是否改回 bge-m3。如果推翻，就新增一份 ADR 取代本文件。
