## 0. 資料結構初始化

- [x] 0.1 建立 `DNA_weights.json` 基準格式（每條規則 ID → weight 0.5，附 meta 欄位：`gamma_base`, `gamma_entropy_threshold`, `gamma_slope`）（14:00）
- [x] 0.2 建立 `error_tensors.json` 初始空陣列，確認追加寫入不覆蓋歷史（14:00）
- [x] 0.3 讀取現行 routing_law.py，列出所有規則 ID（含 openspec_discuss / openspec_implement / arch_design 等），填入 DNA_weights.json 初始值（14:01）
- [x] 0.4 驗證 DNA_weights.json 可被 Python json.load() 讀取，所有 weight 值 ∈ [0.0, 1.0]（14:02）

## 1. Step 1：動態 DNA 空間投影（routing_law.py weight reader）

- [x] 1.1 在 routing_law.py module import 時讀取 DNA_weights.json，失敗時 fallback 為全部 0.5（14:05）
- [x] 1.2 實作序列化協議：weight < 0.3 → 不注入；0.3–0.7 → 正常注入；≥ 0.7 → 前綴加「[強制]」標記（14:06）
- [x] 1.3 在 `run()` 中，按序列化協議篩選規則清單，輸出規則優先序列表（文字，不是向量）（14:07）
- [x] 1.4 驗證：人工把某條規則 weight 設為 0.2，確認下輪該規則確實不出現在 prompt 中（14:08）
- [x] 1.5 驗證：weight 設 0.8 的規則，prompt 中出現「[強制]」前綴（14:09）

## 2. Step 2：幾何場景張量塌縮（場景地圖降維）

- [x] 2.1 在 before_prompt_hook() 中執行 locate（find）掃描，限定近 7 天有修改的路徑（14:12）
- [x] 2.2 按目錄深度與 mtime 加權，截取最多 40 條路徑（降維輸出精簡路徑清單）（14:13）
- [x] 2.3 把路徑清單序列化為純文字（每行一條），附加到 Step 1 的規則清單後（14:14）
- [x] 2.4 驗證：場景地圖在 prompt 中可讀，行數 ≤ 40（14:15）

## 3. Step 3：通用熵能阻尼器（γ 係數計算）

- [x] 3.1 實作語義資訊熵計算：對使用者輸入分詞，計算 Shannon entropy（14:18）
- [x] 3.2 熵值 > `gamma_entropy_threshold`（DNA_weights.json meta 欄位）時，計算 γ = gamma_base + entropy * gamma_slope（14:19）
- [x] 3.3 把 {熵值, γ} 記錄進本輪日誌（verbose_log.md 或 log-YYYY-MM-DD.md），供 baker 學習調整 γ 設定（14:20）
- [x] 3.4 γ 注入到 Step 4 的 prompt context（以 max_loops 上限的連續版本呈現）（14:21）

## 4. Step 4–5：量子式單發快門 + 順流流式釋放

- [x] 4.1 確認 before_prompt_hook() 把（Step1 規則清單 + Step2 路徑清單 + Step3 γ 參數）打包成單次 prompt（14:24）
- [x] 4.2 確認 Claude CLI 呼叫方式為非交互模式 `--print`，不允許多輪追問（14:25）
- [x] 4.3 驗證 stdout 100% 通透輸出（SSE stream），server.py 不攔截不過濾（14:26）

## 5. Step 6：非同步重力波觀測（Exit Code 軌跡向量）

- [x] 5.1 在 after_response_hook() 中捕捉 Claude CLI exit code（14:29）
- [x] 5.2 建立軌跡向量結構：`{exit_code, command_type, timestamp, session_id}`（14:30）
- [x] 5.3 把軌跡向量暫存到 after_response_hook() 的 context，供 Step 7 使用（14:31）

## 6. Step 7：跌倒偏差矩陣沈澱（error_tensors.json 寫入）

- [x] 6.1 在 scan() 中依違規類型計算偏差值 L：路徑錯誤 L=1.0、幻覺寫入 L=0.8、超時 L=0.5、警告型 L=0.3（14:34）
- [x] 6.2 把 `{L, 軌跡向量, 觸發規則 ID, timestamp}` 追加寫入 error_tensors.json（14:35）
- [x] 6.3 觸發規則 ID 必須對應 DNA_weights.json 的 key，讓 baker 能用 ID 索引更新 weight（14:36）
- [x] 6.4 驗證：人工觸發一次違規，確認 error_tensors.json 新增一筆記錄，格式正確（14:37）

## 7. Step 8：非同步空間拓撲補償（correction 欄位）

- [x] 7.1 在 scan() 偵測到路徑錯誤時，執行 find/grep 找出正確路徑（14:40）
- [x] 7.2 把正確路徑座標寫入該筆 error_tensors 記錄的 `correction` 欄位（14:41）
- [x] 7.3 建立計數器（counter.json 或 error_tensors.json meta）：新增 correction 記錄時 +1，達 5 次觸發 Step 9（14:42）
- [x] 7.4 驗證：correction 欄位存在且包含有效路徑字串（14:43）

## 8. Step 9–10：反向傳播基因反思 + 基因矩陣自我修正（weight_baker.py）

- [x] 8.1 建立 `weight_baker.py`，讀取 error_tensors.json，計算每條規則的命中次數與平均 L 值（14:46）
- [x] 8.2 實作 EMA 梯度調整：`new_weight = old_weight * 0.85 + hit_rate * 0.15`，同時根據高熵任務 L 調整 gamma_slope（14:47）
- [x] 8.3 對 correction 有效（correction 欄位非空）的規則，提升 weight；高 L 的規則降低 weight（14:48）
- [x] 8.4 Step 10：驗證所有 weight ∈ [0.1, 0.95]（clamp），無 NaN、無負值；通過後才覆寫 DNA_weights.json（14:49）
- [x] 8.5 封存 error_tensors.json 中 > 30 天的記錄到 error_tensors_archive.json（14:50）
- [x] 8.6 提供雙觸發機制：計數器達 5 次觸發 OR 深夜 Cron（先到先得，不重複執行）（14:51）

## 9. scan() 強化（來自 log 討論的缺口修補）

- [x] 9.1 新增偵測規則：「Write 工具被呼叫，但當輪 tasks.md 無新增 [ ] 條目」→ L=0.8 記入 error_tensors.json（14:54）
- [x] 9.2 把「好」「對」「可以」「沒問題」「那就」加入 `_OPENSPEC_IMPLEMENT_RE`（解決 log 討論記錄的授權語漏洞）（14:55）
- [x] 9.3 驗證 `_OPENSPEC_IMPLEMENT_RE` 的新 pattern 不誤觸非授權語境（14:56）
- [x] 9.4 補強「架構設計類問題強制 deep_research.py」法條的 regex，使技術選型討論必定觸發（14:57）

## 10. 整合驗證與基準快照

- [x] 10.1 把現行 server.py + kitchen_hooks.py + routing_law.py 複製進 `arcus/kitchen-snapshot/` 作為版控基準（15:00）
- [x] 10.2 完整端到端驗證：一輪對話中故意觸發違規 → 確認 error_tensors.json 有新記錄 → 手動執行 weight_baker.py → 確認 DNA_weights.json 更新（15:01）
- [x] 10.3 確認 routing_law.py 讀取更新後的 DNA_weights.json，規則注入行為隨 weight 變化（15:02）
- [x] 10.4 建立 hotfix 程序說明：routing_law.py 凍結後發現 bug 的處理流程（建票 → hotfix commit → 記錄 tasks.md）（15:03）

## 架構索引（Step → 任務對照表）

| 合體版 Step | 任務編號 | 說明 |
|---|---|---|
| Step 1 動態 DNA 空間投影 | 0.1–0.4, 1.1–1.5 | weight loader + 序列化協議 |
| Step 2 幾何場景張量塌縮 | 2.1–2.4 | locate → 路徑清單 |
| Step 3 通用熵能阻尼器 | 3.1–3.4 | 熵值 → γ 係數 |
| Step 4–5 單發快門 + 流式釋放 | 4.1–4.3 | before_prompt 打包 + SSE |
| Step 6 重力波觀測 | 5.1–5.3 | exit code → 軌跡向量 |
| Step 7 偏差矩陣沈澱 | 6.1–6.4 | L 分級 → error_tensors |
| Step 8 拓撲補償 | 7.1–7.4 | correction 欄位 |
| Step 9–10 基因反思 + 自我修正 | 8.1–8.6 | weight_baker + clamp + cron |
| 缺口修補 (log 討論) | 9.1–9.4 | scan() + regex + deep_research 強化 |
| 整合驗證 | 10.1–10.4 | 快照 + 端到端測試 + hotfix 程序 |


## 繪圖機制優化（2026-07-13）draw cmd

把 learn-thesis 的繪圖引擎 draw_docx_figure.py 包成 arcus_do 的第 9 個 cmd `draw`，
讓 arcus 自己（而非本機事後渲染）操作繪圖引擎產出真向量概念圖；紀律焊進工具層，其他專案自動繼承。

- [x] D.1 讀通 draw_docx_figure.py 介面：`--spec/--out` 產 SVG+PNG、`--verify` 回文字報告 exit0/3；五原語 rect/line/polygon/ellipse/text ＋ arc_arrow ＋ connect（具名 id 自動接方塊邊）
- [x] D.2 環境驗證：GCP python3 有 matplotlib/fontTools/python-docx，用現成規格跑通 verify＋產圖
- [x] D.3 arcus_core.py 加 `_arcus_draw()`：引擎路徑寫死在 dispatch 層，模型不必也無法自己 bash 找工具
- [x] D.4 紀律焊進工具：一律先 `--verify`，不通過回報告不產圖；通過才產圖；永不回傳 PNG 位元組、只回 URL
- [x] D.5 draw 掛進 `_arcus_do_dispatch`、補進 `_ARCUS_TOOL` enum 與說明（八 cmd → 九 cmd）
- [x] D.6 接線測試：import arcus_core 直接呼叫 `dispatch('draw')`，verify_only 與產圖兩路皆通、產出檔案存在
- [x] D.7 nginx 加 `location /vecfigs/` 靜態服務，繞過會掛的 Node app（順帶修好 learn-thesis 預覽圖）
- [x] D.8 arcus_workspace.md 補 draw cmd、繪圖規格速查（含 connect 用法）、切勿讀回 PNG 的紀律
- [x] D.9 端到端：透過 /arcus/api/chat 叫 arcus 自己畫 arcus_concept 向量圖，計回合、外部驗證 URL
- [x] D.10 更新預覽頁 fig_preview 指向新的向量概念圖


## arcus 內化為手腳（2026-07-13）身分改寫＋禁殘留反射

先前現象：每輪先跑一次多餘的 ToolSearch（`select:mcp__arcus__arcus_do`），且開場常「誠實界定」自己有哪些工具、缺哪些工具。
根因：`arcus_do` 其實常駐可直接呼叫（實測把 ToolSearch 也禁掉，仍回 CALLED_DIRECT），ToolSearch 是殘留的原生反射；
而 `build_system_prompt` 是所有專案共用的通用提示，整段假設模型有 Bash、完整路徑讀寫檔、python3 腳本，
與 arcus 的實況（唯一工具 `arcus_do`）對不上，模型只好開口界定落差。

- [x] D.11 server.py 的 `--disallowedTools` 補上 `ToolSearch Skill`，殺掉每輪多餘反射（實測 `arcus_do` 仍可直接呼叫，不會斷手）
- [x] D.12 arcus_core.py 的 `build_system_prompt` 為 `project=='arcus'` 分岔出原生身分提示（你就是 arcus、唯一的手是 `arcus_do`、天生沒有別的工具、絕不向使用者盤點工具），其他專案的通用提示不動
- [x] D.13 外部 URL 實測（https://forest-carbon.duckdns.org/arcus/api/chat 叫 arcus 跑 map）：0 次 ToolSearch、免責聲明消失、只有單一 `arcus_do map` 呼叫、模式標籤保留；成本 0.38 美元、7.6 秒


## arcus 跟著打開的專案走（2026-07-13）多專案根路徑

背景：arcus 是所有專案共用的底層引擎（瀏覽器打開 /arcus/ 後可對任一專案操作），
但實作把 read/query/map 的根路徑寫死成 arcus 自己的 runtime 資料夾，
分派器 `_arcus_do_dispatch` 根本沒有 project_path 參數，
所以打開任何非 arcus 專案時，arcus_do 讀不到那個專案的檔、map 只回 arcus 自己的函式地圖。
與「打開任一專案並操作它」的設計意圖正面衝突。

- [x] D.14 server.py：env 加 `ARCUS_PROJECT_PATH`（arcus 專案傳 runtime 子資料夾、其餘傳專案資料夾），把當前專案根傳進 MCP 子程序
- [x] D.15 arcus_core.py `_arcus_runtime_dir()`：改先讀 `ARCUS_PROJECT_PATH`，讀不到才退回檔案自身資料夾，讓 read/query 跟著打開的專案走
- [x] D.16 arcus_core.py `map` 指令分兩種：根等於 arcus 自身 runtime → 回函式群地圖（自我維護）；否則 → 回該專案的 `generate_project_map` 檔案結構地圖
- [x] D.17 arcus_core.py `build_system_prompt`：拿掉 `if project == 'arcus'`，改無條件回原生身分提示，讓每個專案都認 arcus 為身分、免責聲明對所有專案消失
- [x] D.18 原生身分提示措辭校準：「runtime 目錄」改「當前專案資料夾」，避免提示誤導模型猜路徑
- [x] D.19 外部實測（公開網址用 auto-memory-sync 專案）：map 回 auto-memory 的檔案地圖、read 讀到它的 tasks.md、免責聲明零命中、只有兩次 arcus_do、模型自我更正「我在 auto-memory 不是 arcus」
