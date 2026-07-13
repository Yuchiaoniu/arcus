## Context

系統現況：routing_law.py 同時承擔「規則定義」與「自我演化」兩個職責，每次演化需修改 Python 代碼。Kitchen 運行在 GCP VM（forest-carbon），server.py 透過 SSE 串流回應瀏覽器，kitchen_hooks.py 在每輪 prompt 建構前後執行。

目標：把演化載體從「代碼文字」轉為「數值向量」。

## Goals / Non-Goals

**Goals:**
- routing_law.py 凍結，不再因學習而改動
- 每條規則有獨立的 weight 值，weight 決定注入強度
- 每輪失敗事件自動記入 error_tensors.json
- weight_baker.py 可手動或定時對 weights 做梯度調整
- Kitchen 現有所有檔案納入 arcus 專案作為版控基準

**Non-Goals:**
- 不做神經網路或 embedding（保持可解釋性）
- 不做 A/B testing 框架
- 不改動 server.py 的 SSE 串流邏輯
- 不做跨 VM 的分散式 weight 同步

## Decisions

**D1：weight 存為 JSON，不存資料庫**
每輪啟動讀一個小 JSON（< 10KB）比連資料庫快，且人工可直接編輯做強制覆寫。

**D2：error_tensors.json 只追加，不覆寫**
失敗事件是訓練信號，不能刪，baker 跑完後只更新 DNA_weights.json，error_tensors.json 保留完整歷史。

**D3：routing_law.py 的 weight loader 在 import 時執行一次**
不做每輪重新讀取（避免 I/O），服務重啟時自動載入最新 weights。輕量調整（< 0.05 變化）不需要重啟。

**D4：weight 閾值設 0.3**
weight < 0.3 的規則不注入 prompt（省 token）；weight ≥ 0.3 依值線性縮放注入強度。初始值全設 0.5（中性）。

**D5：baker 使用簡單指數移動平均**
`new_weight = old_weight * 0.85 + hit_rate * 0.15`
不用 SGD（不需要 PyTorch），純 Python 計算，GCP VM 免 GPU。

## Architecture

```
每輪對話流程：
  輸入 prompt
    → kitchen_hooks.py before_prompt_hook()
      → routing_law.py run()
        ★ 讀 DNA_weights.json（已在 import 時載入記憶體）
        → 把 weight ≥ 0.3 的規則注入 prompt，強度依 weight 縮放
    → Claude CLI 呼叫
    → kitchen_hooks.py after_response_hook()
      → routing_law.py scan()
        ★ 偵測違規 → 序列化進 error_tensors.json（追加）

每日 / 每 5 次違規後（cron 或手動）：
  weight_baker.py
    → 讀 error_tensors.json
    → 計算各規則命中率與平均偏差 L
    → EMA 梯度調整
    → 覆寫 DNA_weights.json
    → 下次 routing_law.py import 時生效（需重啟）
```

## Risks / Trade-offs

- [weight 漂移] → baker 設 min/max clamp（0.1–0.95），防止規則被永久抑制或過度強化
- [error_tensors.json 無限增長] → baker 跑完後封存 > 30 天的記錄到 error_tensors_archive.json
- [routing_law.py 凍結後發現 bug] → 允許 hotfix commit，但每次 hotfix 需在 arcus tasks.md 開票記錄

## Hotfix 程序（routing_law.py 凍結後的 bug 修復流程）

routing_law.py 在 arcus 架構下被視為「凍結的物理定律」——只有 DNA_weights.json 應演化。
若發現 routing_law.py 本身有 bug，遵照以下流程：

1. **在 arcus/tasks.md 新增 [ ] 條目**
   格式：`- [ ] hotfix-YYYY-MM-DD：<bug 描述與修復方案>（HH:MM）`

2. **修復 routing_law.py**
   只改 bug，不擴充功能，不改任何數值常數（常數變更走 DNA_weights.json）

3. **更新 kitchen-snapshot/**
   `cp routing_law.py arcus/kitchen-snapshot/routing_law.py`

4. **把 tasks.md 條目標記為 [x]**
   記錄實際修改摘要（改了哪幾行、修了什麼）

5. **（選擇性）調整 DNA_weights.json**
   若 bug 是某條規則的 false positive 造成，考慮直接降低該規則 weight，
   而不是修改 regex —— 數字演化優先於代碼變更。
