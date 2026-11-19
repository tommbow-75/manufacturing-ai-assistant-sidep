# 08: Streamlit 監控儀表板

**Branch:** feat/v0.2.4-streamlit-dashboard
**Blocked by:** 06 預測 API 與容器化、07 預測紀錄與漂移偵測
**Blocks:** 15 MVP 交付：跨工具問答與 README
**Status:** todo
**學習目標:** SPC 管制圖與 Cpk 的計算和解讀，並跟 ML 風險分數對照。

**What to build:** 擁有者打開儀表板，依序看到：機台狀態表（每台最新風險分數即時呼叫 API，結果暫存幾分鐘）、故障率趨勢（直接讀 MySQL，看得出 3 號機後段上升）、SPC 管制圖（±3σ）與功率 Cpk（規格界限 3,500–9,000 W）、漂移指標（來自 `/metrics`）。API 沒啟動時，該區塊顯示提示，不會整頁錯誤。

- [ ] 頁面順序與資料來源符合 D22；風險分數有快取
- [ ] 管制界限與 Cpk 的計算抽成獨立函式並有單元測試（以手算小例子驗證）（D16）
- [ ] API 或資料庫無法連線時，各區塊各自降級顯示
- [ ] 加入 compose profile；README 啟動步驟與截圖
- [ ] 實作時深入講解 Cpk 與管制圖，以及它跟模型風險分數的差異
- [ ] 面試筆記補上本模組的設計取捨與 3 個追問
- [ ] M2 完成：打 tag `m2-model-service`
