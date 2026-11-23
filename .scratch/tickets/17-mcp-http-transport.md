# 17: MCP HTTP 傳輸與存取控制

**Branch:** feat/v0.4.0-mcp-http-transport
**Blocked by:** 16 MVP 交付：跨工具問答與 README
**Status:** todo
**學習目標:** 傳輸層與工具層分離；開了網路埠之後的驗證與授權。

**What to build:** MCP server 可以用 HTTP 模式在 docker-compose 裡啟動，跟 stdio 模式共用同一份工具定義；沒有通過驗證的連線會被拒絕。stdio 模式與 Claude Desktop 照常可用。

- [ ] 開工前走訪待決分支「MCP 改用 HTTP 後的存取控制」，結論補進設計樹（必要時新增 ADR）
- [ ] 同一份 server，以設定切換傳輸方式（D30、D34）
- [ ] 加入 compose profile；驗證用的憑證只放環境變數
- [ ] 測試：沒有憑證或憑證錯誤被拒絕、正確憑證可以列出 4 個工具
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
