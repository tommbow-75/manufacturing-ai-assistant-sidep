---
status : Accepted
---

## Context
RAG 需要向量資料庫存放 SOP 切塊。候選有 Qdrant、Chroma 和 Pinecone。製造業重視資料不出廠，雲端託管的 Pinecone 不符合這個情境。Chroma 多半以內嵌模式使用，比較難展示「以獨立服務部署」的平台能力。

## Decision
使用 Qdrant，在 docker-compose 自架；單元測試使用 Qdrant 的記憶體模式（D23）。

## Consequences
- 正面：符合地端部署的情境；支援 payload 過濾（`related_failure`、`process`）；測試不需要啟動容器。
- 負面：多一個要維護的容器和持久化目錄；資料量只有幾十段，Qdrant 的規模優勢在這個專案用不到。
