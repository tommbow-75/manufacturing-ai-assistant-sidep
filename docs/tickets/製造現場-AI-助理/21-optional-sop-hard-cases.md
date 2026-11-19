# 21: 選做 SOP 與困難題擴充

**Branch:** feat/v0.5.0-optional-sop-hard-cases
**Blocked by:** 11 檢索評估與 embedding 選定
**Blocks:** None
**Status:** todo
**學習目標:** 檢索的困難案例：相似文件與干擾項如何拉低 Hit@1，以及如何改善。

**What to build:** 加入選做的 3 份 SOP（RTR-001 相似文件、PLT-001、AOI-001 干擾項），重新索引並跑評估，擁有者看到加入前後的 Hit@1、Hit@3、MRR 比較，以及相似文件造成的混淆案例；必要時調整切塊或門檻。

- [ ] Claude 產出 3 份骨架，擁有者填寫內容，通過格式檢查器（D27、D28）
- [ ] 評估題組補上對應的困難題
- [ ] 加入前後的指標比較與失敗分析寫進文件
- [ ] 若調整門檻，同步更新 `search_sop` 的設定
- [ ] 面試筆記補上「相似文件如何處理」的追問
