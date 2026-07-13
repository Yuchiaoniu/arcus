#!/usr/bin/env bash
# status.sh — Arcus 現況速查（§46.5）
# 一次看清：正在跑的 server 何時啟動、各核心程式檔改過沒、哪一支改了但還沒被重啟載入。
# 判官兩度推薦：省掉每輪臨場拼多行 Bash 查行程／查最後修改時間（曾拼錯一次燒掉 5,723 token）。
# 判準：某支程式檔的「最後修改時間」比「行程啟動時間」還新 → 代表改了卻還沒被載入，需要重啟。

set -u
ARCUS_DIR="$HOME/.claude/tools/project-arcus"
PORT=7800

echo "===== Arcus 狀態（$(date '+%Y-%m-%d %H:%M:%S')）====="

# 1) 找出佔用 7800 埠的 server 行程與啟動時間
PID="$(fuser "${PORT}/tcp" 2>/dev/null | tr -d ' ')"
if [ -z "${PID}" ]; then
  echo "server（埠 ${PORT}）：未在執行"
  START_EPOCH=0
else
  LSTART="$(ps -o lstart= -p "${PID}" 2>/dev/null)"
  ETIME="$(ps -o etime= -p "${PID}" 2>/dev/null | tr -d ' ')"
  START_EPOCH="$(date -d "${LSTART}" +%s 2>/dev/null || echo 0)"
  echo "server（埠 ${PORT}）：行程 ${PID} 執行中"
  echo "  啟動時間：${LSTART}"
  echo "  已執行：  ${ETIME}"
fi

echo
echo "----- 核心程式檔（最後修改時間 vs 行程啟動時間）-----"
printf '%-22s %-18s %s\n' "檔名" "最後修改" "狀態"
for f in server.py arcus_hooks.py smart_brake.py routing_law.py weight_baker.py; do
  p="${ARCUS_DIR}/${f}"
  if [ ! -f "${p}" ]; then
    printf '%-22s %-18s %s\n' "${f}" "-" "（不存在）"
    continue
  fi
  MEPOCH="$(stat -c %Y "${p}")"
  MHUMAN="$(date -d "@${MEPOCH}" '+%m-%d %H:%M:%S')"
  if [ "${START_EPOCH}" -gt 0 ] && [ "${MEPOCH}" -gt "${START_EPOCH}" ]; then
    STATUS="★ 改過但未載入（需重啟）"
  else
    STATUS="已載入"
  fi
  printf '%-22s %-18s %s\n' "${f}" "${MHUMAN}" "${STATUS}"
done

echo
echo "----- 專案資料檔（最後修改時間）-----"
PROJ="$HOME/.claude/openspec/changes/auto-memory-sync"
printf '%-22s %s\n' "檔名" "最後修改"
for f in STATE.md tasks.md memory.md; do
  p="${PROJ}/${f}"
  if [ -f "${p}" ]; then
    printf '%-22s %s\n' "${f}" "$(date -d "@$(stat -c %Y "${p}")" '+%m-%d %H:%M:%S')"
  fi
done
