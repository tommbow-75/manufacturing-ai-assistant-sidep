# 16: MCP HTTP 傳輸與存取控制

**Branch:** feat/v0.4.0-mcp-http-transport
**Blocked by:** 14 MCP search_sop 工具
**Blocks:** 23 作品集打磨與 demo
**Status:** todo
**學習目標:** 從本機 stdio 到網路服務：開了網路埠之後的身分驗證與攻擊面。

**What to build:** MCP server 可以用 HTTP 模式在 docker-compose 裡啟動，跟 stdio 模式共用同一份工具定義；沒有通過驗證的連線會被拒絕。stdio 模式與 Claude Desktop 照常可用。

- [ ] 開工前走訪待決分支「MCP 改用 HTTP 後的存取控制」，結論補進決策樹
- [ ] 同一份 server，以設定切換傳輸方式（D30、D34）
- [ ] 加入 compose profile；驗證用的憑證只放環境變數
- [ ] 測試：沒有憑證或憑證錯誤被拒絕、正確憑證可以列出 4 個工具
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
