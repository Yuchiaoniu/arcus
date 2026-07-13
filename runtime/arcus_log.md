# Arcus 維護 log（唯一 log 檔）

> 每筆固定格式：`## [分類] YYYY-MM-DD HH:MM` 換行後接內容。
> 寫入用 core.append_arcus_log(分類, 內容)；分類檢視用 server 的 /arcus/api/log/classified。

## [部署] 2026-07-13 11:11
ADDON v1 上線：新增行型模板(emit_*)、暫存區引擎(stage_*)、維護log(arcus_log.md)；依指示砍除攔錯閘門與錨點斷言。

## [部署] 2026-07-13 11:29
ADDON v2：query_function_map／emit_selftest／append_arcus_log_batch 上線，分析查詢/測試/記錄三環補齊。

## [測試] 2026-07-13 11:29
v2 自我測試通過：地圖無漂移、emit_selftest 產測跑通、批次記錄成功。
