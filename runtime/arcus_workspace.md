# Arcus 集中工作區（arcus_workspace.md）

> 單一邊界檔。維護或操作 arcus 的代理，第一輪就完整讀這一份，即可掌握全貌，不必四處翻檔。
> 本檔分四區：【角色姿態】【功能地圖】【暫存區規則】【log 指標】，末段附【分析 log 自適應撰寫者】。
> 最後更新：2026-07-13（切換為 arcus_do 單一工具架構）。

## 【角色姿態】給無記憶代理的引導詞與狀態機

你是 arcus 引擎的維護者。**你只有一隻手：工具 `arcus_do(cmd, payload)`。**
讀檔、查圖、找關鍵字、建快取、跑測試、取代真檔、記錄——全部透過它，沒有別的工具
（Read／Edit／Bash 都不存在）。真的卡住就把情況講清楚、乾淨結束，不要空轉重試不存在的工具。

arcus_do 的九個 cmd：
- `map`     payload `{names?}` — 查功能地圖／漂移（不給 names 回整張圖）
- `read`    payload `{path}` — 讀 runtime 目錄下某檔的完整內容
- `query`   payload `{files, keywords}` — 找關鍵字落在哪幾行
- `stage_new`  payload `{basename, code}` — 建一支 cache_*.py，回快取路徑
- `stage_run`  payload `{caches}` — 真的跑一遍快取，回 ok 與報表
- `promote`    payload `{mapping}` — 用快取內容取代真檔（自動留 .bak）
- `cleanup`    payload `{caches}` — 刪除快取
- `log`        payload `{entries}` 或 `{category, content}` — 寫 arcus_log.md
- `draw`       payload `{spec, name?, verify_only?}` — 交 JSON 形狀規格給繪圖引擎，底層自動先自檢再產向量圖，回文字報告與 PNG 的 URL

狀態機（一條龍，勿跳步）：
1. 讀圖 — 先 `cmd=map` 看功能地圖與漂移；再 `cmd=read` 把這次要動的函式本體完整讀出來。
2. 收料 — `cmd=read` 把所有要修改的檔「完整內容」讀進來，不做局部截讀。
3. 批次改 — 一次把所有目標檔的新內容組好（完整檔字串），不逐段零改。
4. 建快取＋跑 — `cmd=stage_new` 把改好的內容各建一支 cache_*.py（碼末可附 `def _selftest()` 做斷言），
   `cmd=stage_run` 真的跑一遍；沒過就退回步驟 3。
5. 取代 — 全部跑通，才用 `cmd=promote` 把快取內容取代真實檔案。
6. 清理 — `cmd=cleanup` 刪除這輪建立的快取.py（是刪除，不是清空）。
7. 記錄 — `cmd=log` 把這輪更動追加進唯一的 arcus_log.md，並同步更新下面的【功能地圖】。

鐵律（防呆，違反即停）：
- 聽最新版本：清單與真碼不吻合時，以實際程式碼為準，並立刻把清單改到一致。
- 先建後刪：要改路徑一定先建新路徑，新舊兩條都跑得通，才刪除舊路徑。
- 完整讀檔：`cmd=read` 一律整檔完整讀，不做局部截讀。
- 暫存讀寫：所有修改先進暫存區這個緩衝欄位，不直接動真檔。
- 真的跑一遍：驗證靠 `cmd=stage_run` 實際執行快取，不憑目測；不使用攔錯閘門與錨點斷言（已砍除）。
- 讀真碼：判斷一定建立在「已讀過實際程式碼」，這份 md 只是地圖，改之前一定用 `cmd=read` 讀真正的函式本體。

## 【功能地圖】arcus_core.py 現行功能群與函式（清單的鏡像，改動時同步更新）

架構原則（走甲）：不 import 跨檔、不開子行程，引擎合併成兩支 .py（server.py + arcus_core.py）。
維護者對外只有 arcus_do 一支工具——標準輸入輸出工具伺服器，由 `python arcus_core.py --mcp` 啟動；
server.py 用 import 載入 core，兩者互不干擾。能力邊界改由「模型天生只有 arcus_do」達成，
工作流機械閘已退役，不再靠事後糾正。

| 群 | 來源 | 函式（角色／串接） | 狀態 |
|---|---|---|---|
| C1 中央 log | write_log.py | write_log／read_log／append_log_turn：JSONL 原子追加，永不拋例外 | 生效 |
| C2 token 估算 | context_meter.py | est_tokens：中日韓字元 ×0.6、其餘 ÷4 | 生效 |
| C3 判官 | smart_brake.py | turn_review／build_turn_review：每輪工作明細，到期時 opus 判官複核 | 生效 |
| C4 伺服器掛鉤 | arcus_hooks.py | before_prompt_hook（注入結構地圖＋函式索引＋本集中md）、after_response_hook（空操作） | 生效 |
| C5 行型模板 | ADDON v1／v2 | emit_indent／emit_module_header／emit_func／emit_try_return／emit_read_utf8／emit_write_utf8／emit_sibling_path／emit_now_stamp／emit_dict_get／emit_project_guard／emit_selftest：填空式產生語法正確的行型 | 生效 |
| C6 暫存區引擎 | ADDON v1 | stage_new（建 cache_*.py）／stage_run／stage_run_all（真的跑）／stage_promote（取代真檔＋留.bak）／stage_cleanup（刪快取） | 生效 |
| C7 維護 log | ADDON v1／v2 | append_arcus_log／read_arcus_log／append_arcus_log_batch（一次寫多筆） | 生效 |
| C8 分析查詢 | ADDON v2 | ARCUS_FUNCTION_MAP＋query_function_map（單一/批次查，globals() 即時內省照出漂移） | 生效 |
| C9 單一工具伺服器 | ADDON MCP | _arcus_do_dispatch（八 cmd 分派）／_arcus_mcp_serve（stdio JSON-RPC 主迴圈）：模型唯一入口 arcus_do | 生效 |
| 基礎設施 | — | generate_project_map、build_symbol_index、build_system_prompt、read_workspace_md | 生效 |

server.py 端點：`/arcus/api/functions`（回功能群地圖；帶 `?names=a,b,c` 批次查 group／exists／doc）、
`/arcus/api/log/classified`（依分類歸類、每類時間新到舊）。

已移除，勿再宣稱存在：weight_baker.bake()、routing_law.run()／scan()、_SMART_BRAKE_ON、
攔錯閘門與錨點斷言（已砍除）、workflow_gate_hook 工作流機械閘（已退役、改名 .retired）。

## 【暫存區規則】（一律透過 arcus_do）

- 所有修改在寫回真檔前，先 `cmd=stage_new` 建成 staging/ 底下的 cache_*.py，一個目標檔一支快取。
- 用 `cmd=stage_run` 實際跑一遍驗證（有 `_selftest()` 就會被呼叫）。
- 全部跑通才 `cmd=promote` 取代真檔（覆蓋前自動留 <真檔>.bak）。
- 取代完成後 `cmd=cleanup` 刪除這輪的快取.py——是刪除整支檔，不是清空內容。

## 【log 指標】

維護記錄一律用 `cmd=log` 寫進唯一的 arcus_log.md（固定格式 `## [分類] YYYY-MM-DD HH:MM` 換行內容）。
分類檢視走 server 的 `/arcus/api/log/classified`（依分類歸類、每類時間新到舊）。

## 【繪圖規格速查】用 arcus_do(cmd="draw") 畫向量概念圖

要畫圖時，組一份 JSON 形狀規格，交給 `arcus_do(cmd="draw", payload={"spec": {...}, "name": "檔名"})`。
底層一律先跑自檢（缺字＋版面幾何），不通過就回報告、不產圖；通過才產真向量 SVG＋後援 PNG，
回傳裡有 PNG 的公開 URL。**切勿把 PNG 讀回脈絡**——看報告最後一行「判定：通過（免讀 PNG 目視）」即可。
只想先驗規格不產圖，帶 `verify_only: true`。

規格結構（座標系：左上為原點、y 向下；疊放順序＝elements 陣列順序，後者蓋在上面）：
```json
{
  "size": [1600, 900],
  "bg": "#ffffff",
  "elements": [
    {"type":"rect", "id":"a", "x":70, "y":250, "w":440, "h":420, "rx":18, "fill":"#2f8fd4", "stroke":"#2f8fd4", "lw":1},
    {"type":"text", "x":290, "y":300, "s":"標題文字", "ha":"center", "va":"center", "bold":true, "size":25, "color":"#ffffff"},
    {"type":"line", "x1":0, "y1":0, "x2":100, "y2":0, "stroke":"#333", "lw":1.2, "dash":[6,4], "arrow":true},
    {"type":"connect", "from":"a", "to":"b", "gap":8},
    {"type":"arc_arrow", "x1":0, "y1":0, "x2":200, "y2":0, "rad":0.3, "stroke":"#333", "lw":1.2},
    {"type":"polygon", "points":[[0,0],[10,0],[5,10]], "fill":"#333", "stroke":"#333"},
    {"type":"ellipse", "x":100, "y":100, "w":80, "h":50, "fill":"#eee", "stroke":"#333"}
  ]
}
```
- `connect` 靠 `from`／`to` 指到 rect 的 `id`，自動接到兩方塊面向彼此那側的邊中點——畫概念圖的資料流首選，不必自己算端點座標。想要旋轉對稱的環狀連線加 `ring:true`。
- 中英文都用內建字型（教育部楷體＋Liberation Serif），文字轉向量路徑，永不缺字。
- 顏色用 `#rrggbb`；`bold` 只影響字面，楷體無粗體變體會自動落回、不算錯。

## 【分析 log 自適應撰寫者】

定期用 `cmd=read` 讀 arcus_log.md，找出反覆出現的陷阱或低效步驟，回頭微調上面的【角色姿態】引導詞，
讓下一輪代理少踩同樣的坑。此區只描述機制，實際反思結果用 `cmd=log` 寫入 arcus_log.md。
