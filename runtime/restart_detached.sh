#!/usr/bin/env bash
# restart_detached.sh — 直接重啟（§88 起移除 §64 排空輪詢：直殺 7800＋跑 start.sh）
DIR="/home/yuchi/.claude/openspec/changes/arcus/runtime"
{ fuser -k 7800/tcp 2>&1 || true; sleep 2; rm -f "$DIR/arcus.pid"; bash "$DIR/start.sh" 2>&1; } >> "$DIR/restart.log" 2>&1
